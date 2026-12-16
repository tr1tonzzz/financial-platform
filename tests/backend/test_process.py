"""An installed caller must not expose its neighboring dependencies to an OCR interpreter."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

from backend import process


def test_child_uses_package_without_neighboring_site_packages(tmp_path, monkeypatch):
    installed = tmp_path / 'caller-site-packages'
    package = installed / 'backend'
    shutil.copytree(Path(process.__file__).parent, package,
                    ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    # Forwarding the caller's whole site-packages would shadow the child's own
    # standard library, demonstrating environment contamination.
    (installed / 'argparse.py').write_text('raise AssertionError("caller environment leaked")', encoding='utf-8')
    monkeypatch.setattr(process, '__file__', str(package / 'process.py'))
    cwd = tmp_path / 'outside-checkout'
    cwd.mkdir()
    env = {key: value for key, value in os.environ.items() if key != 'PYTHONPATH'}
    result = subprocess.run(process.module_command(sys.executable, 'backend.cli', '--help'),
                            cwd=cwd, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert '--config' in result.stdout
