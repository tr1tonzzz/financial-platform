"""Prepare isolated OCR environments and verify/download the locked model files.

Requires uv and a stable Python 3.12 interpreter supplied with --python.
Optional seed environments/models avoid downloading packages already on this machine.
The inference environment also runs the API, so it gets the web extras too.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tomllib
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from backend.settings import load_settings


def checked_model(path, digest, url, seed=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f'Existing model hash differs: {path}')
        return
    if seed and seed.exists():
        body = seed.read_bytes()
    else:
        with urlopen(url, timeout=90) as response:
            body = response.read(128 * 1024 * 1024 + 1)
    if len(body) > 128 * 1024 * 1024 or hashlib.sha256(body).hexdigest() != digest:
        raise ValueError(f'Download/seed hash differs from model lock: {path.name}')
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_bytes(body)
    temporary.replace(path)


# Each environment: lock name, packages installed on top of the project, project extras.
ENVIRONMENTS = {
    'detection': (['paddleocr==3.3.2', 'paddlepaddle==3.2.2', 'paddlex==3.3.13'], []),
    'inference': (['torch==2.14.1', 'torchvision==0.29.1', 'pillow==10.2.0', 'einops==0.2.0', 'gdown==4.4.0',
                   'pyyaml', 'vietocr==0.3.13'], ['web', 'web-test']),
}
TOOLS = ['pytest', 'pip', 'wheel', 'setuptools']

# Runs inside the target environment: walks installed package metadata from the
# given requirements (with extras and markers) and prints the pinned set reached.
CLOSURE = """
import json, re, sys
from importlib.metadata import distribution, PackageNotFoundError
from packaging.requirements import Requirement
def key(name): return re.sub(r'[-_.]+', '-', name).lower()
visited, found = set(), {}
queue = [Requirement(r) for r in json.loads(sys.argv[1])]
while queue:
    req = queue.pop()
    try:
        dist = distribution(req.name)
    except PackageNotFoundError:
        continue
    found[key(dist.metadata['Name'])] = dist.version
    for extra in {'', *req.extras}:
        if (key(req.name), extra) not in visited:
            visited.add((key(req.name), extra))
            queue += [d for d in map(Requirement, dist.requires or [])
                      if d.marker is None or d.marker.evaluate({'extra': extra})]
print(json.dumps([f'{name}=={version}' for name, version in sorted(found.items())]))
"""


def project_requirements(extras):
    """Requirements declared in the current pyproject.toml.

    Read from the checkout rather than the installed project metadata, which can
    be older and still list packages the project no longer uses.
    """
    project = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))['project']
    return [*project['dependencies'], *(r for extra in extras for r in project['optional-dependencies'][extra])]


def freeze_lock(name, executable):
    """Record the installed versions reachable from what this environment declares, then write the lock.

    Packages installed by hand for other tools (design checks, experiments) are left
    out, so a fresh setup installs only what the pipeline and API need.
    """
    packages, extras = ENVIRONMENTS[name]
    roots = [*packages, *project_requirements(extras), *TOOLS]
    pinned = json.loads(subprocess.check_output([str(executable), '-c', CLOSURE, json.dumps(roots)], text=True))
    (ROOT / 'config' / f'requirements-{name}.macos.lock.txt').write_text('\n'.join(pinned) + '\n', encoding='utf-8')
    return len(pinned)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', type=Path, default=ROOT / 'config/pipeline.json')
    parser.add_argument('--python', type=Path, help='Python 3.12 used to create the environments')
    parser.add_argument('--detector-seed', type=Path)
    parser.add_argument('--inference-seed', type=Path)
    parser.add_argument('--detector-model-seed', type=Path)
    parser.add_argument('--weights-seed', type=Path)
    parser.add_argument('--freeze-locks', action='store_true', help='Record installed macOS dependencies after smoke tests')
    parser.add_argument('--freeze-only', action='store_true',
                        help='Only record locks from the existing, already tested environments; install nothing')
    args = parser.parse_args()
    if sys.platform != 'darwin':
        parser.error('This installer uses macOS dependency locks; Windows locks are kept separately')
    settings = load_settings(args.config)
    executables = {'detection': settings.detector_python, 'inference': settings.inference_python}
    if args.freeze_only:
        for name, executable in executables.items():
            print(f'{name}: {freeze_lock(name, executable)} packages locked')
        return
    if not args.python:
        parser.error('--python is required unless --freeze-only')
    version = subprocess.check_output([str(args.python), '-c', 'import sys; print(sys.version_info[:2])'], text=True).strip()
    if version != '(3, 12)':
        parser.error('--python must be Python 3.12')
    uv = shutil.which('uv')
    if not uv:
        parser.error('Install uv or put it on PATH')
    cache = settings.workspace / 'runtime/uv-cache'
    for name, seed in [('detection', args.detector_seed), ('inference', args.inference_seed)]:
        executable = executables[name]
        initial, extras = ENVIRONMENTS[name]
        environment = executable.parent.parent
        if not executable.exists():
            subprocess.run([uv, '--cache-dir', str(cache), 'venv', '--python', str(args.python), str(environment)], check=True)
            if seed:
                seed_python = seed / 'bin/python'
                query = 'import site,json; print(json.dumps(site.getsitepackages()))'
                source = Path(json.loads(subprocess.check_output([str(seed_python), '-c', query], text=True))[0])
                destination = Path(json.loads(subprocess.check_output([str(executable), '-c', query], text=True))[0])
                shutil.copytree(source, destination, dirs_exist_ok=True)
        lock = ROOT / 'config' / f'requirements-{name}.macos.lock.txt'
        install = [uv, '--cache-dir', str(cache), 'pip', 'install', '--python', str(executable)]
        if lock.exists():
            # Install the tested package set without resolving additional training
            # extras that are not used by this inference pipeline.
            subprocess.run([*install, '--no-deps', '-r', str(lock)], check=True)
        elif not seed:
            # VietOCR pins training extras the pipeline does not use; install it without them.
            subprocess.run([*install, *(p for p in initial if not p.startswith('vietocr'))], check=True)
            subprocess.run([*install, '--no-deps', *(p for p in initial if p.startswith('vietocr'))], check=True)
        project = str(ROOT) + (f'[{",".join(extras)}]' if extras else '')
        subprocess.run([*install, project, 'pytest', 'pip', 'wheel', 'setuptools<81'], check=True)
    detector = json.loads(settings.detector_lock.read_text(encoding='utf-8'))
    for filename, digest in detector['files_sha256'].items():
        checked_model(settings.paddle_model_dir / filename, digest,
                      f'https://huggingface.co/PaddlePaddle/{detector["model"]}/resolve/main/{filename}',
                      args.detector_model_seed / filename if args.detector_model_seed else None)
    recognizer = json.loads(settings.vietocr_lock.read_text(encoding='utf-8'))
    checked_model(settings.vietocr_weights, recognizer['weights_sha256'], recognizer['weights_url'], args.weights_seed)
    if args.freeze_locks:
        for name, executable in executables.items():
            freeze_lock(name, executable)
    print('OCR environments and model hashes ready')


if __name__ == '__main__':
    main()
