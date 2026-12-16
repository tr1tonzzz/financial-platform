"""Initialize/start a project-owned development cluster without resetting existing data."""
import argparse
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from backend.settings import load_settings


# Lowest PostgreSQL major the project is tested on (13/12/2026: server 18.1).
MINIMUM_MAJOR = 18


def major(directory, suffix):
    """Major version of the PostgreSQL binaries in a directory, e.g. 18 for "pg_ctl (PostgreSQL) 18.1"."""
    output = subprocess.run([str(directory / ('pg_ctl' + suffix)), '--version'],
                            capture_output=True, text=True).stdout
    found = re.search(r'(\d+)(?:\.\d+)?', output)
    return int(found.group(1)) if found else 0


def find_bin(explicit=None, cluster_major=None):
    """First PostgreSQL bin directory whose version fits the project and the existing cluster.

    A data directory can only be started by pg_ctl of the same major that created it,
    so an existing cluster fixes the major exactly. An older pg_ctl earlier in PATH
    (for example Homebrew 17) is skipped instead of failing on the cluster.
    """
    suffix = '.exe' if os.name == 'nt' else ''
    choices = [Path(explicit)] if explicit else []
    if not explicit:
        if os.environ.get('POSTGRES_BIN'):
            choices.append(Path(os.environ['POSTGRES_BIN']))
        executable = shutil.which('pg_ctl')
        if executable:
            choices.append(Path(executable).parent)
        choices += [ROOT / '.tools/postgresql/pgsql/bin']
        choices += sorted(Path('/Library/PostgreSQL').glob('*/bin'), reverse=True)
        choices += sorted(Path('/opt/homebrew/opt').glob('postgresql*/bin'), reverse=True)
    skipped = []
    for directory in choices:
        if not all((directory / (name + suffix)).is_file() for name in ['pg_ctl', 'initdb', 'psql', 'createdb']):
            continue
        version = major(directory, suffix)
        if version >= MINIMUM_MAJOR and cluster_major in (None, version):
            return directory
        skipped.append(f'{directory} ({version})')
    need = f'major {cluster_major} (existing cluster)' if cluster_major else f'major {MINIMUM_MAJOR} or newer'
    raise ValueError(f'PostgreSQL binaries with {need} not found; provide --bin-dir or POSTGRES_BIN. '
                     f'Skipped: {", ".join(skipped) or "none"}')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', type=Path, default=ROOT / 'config/pipeline.json')
    parser.add_argument('--bin-dir', type=Path)
    parser.add_argument('--port', type=int, default=55433)
    # Preserve the original defaults when restarting a Windows development cluster.
    parser.add_argument('--role', default='vnm_pipeline' if os.name == 'nt' else 'financial_pipeline')
    parser.add_argument('--database', default='vnm2025_pipeline' if os.name == 'nt' else 'financial_pipeline')
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535 or any(not re.fullmatch(r'[a-z][a-z0-9_]{0,62}', value) for value in [args.role, args.database]):
        parser.error('Use a valid port and lowercase SQL identifiers')
    settings = load_settings(args.config)
    runtime = settings.workspace / 'runtime'
    runtime.mkdir(parents=True, exist_ok=True)
    password_file = runtime / 'pipeline-password.txt'
    cluster = runtime / 'pipeline-postgres'
    cluster_major = int((cluster / 'PG_VERSION').read_text().strip()) if (cluster / 'PG_VERSION').exists() else None
    if cluster_major is not None and cluster_major < MINIMUM_MAJOR:
        raise ValueError(f'Existing cluster is PostgreSQL {cluster_major}; upgrade it to {MINIMUM_MAJOR}+ before use')
    binaries = find_bin(args.bin_dir, cluster_major)
    suffix = '.exe' if os.name == 'nt' else ''
    options = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}

    def command(name, *arguments, **kwargs):
        return subprocess.run([str(binaries / (name + suffix)), *map(str, arguments)], **options, **kwargs)

    if cluster.exists() and not (cluster / 'PG_VERSION').exists() and any(cluster.iterdir()):
        raise ValueError('Existing incomplete cluster must be inspected; refusing to reset it')
    if not password_file.exists():
        if (cluster / 'PG_VERSION').exists():
            raise ValueError('Existing cluster password is missing; refusing to change credentials')
        password_file.write_text(secrets.token_hex(24), encoding='ascii')
    if os.name != 'nt':
        password_file.chmod(0o600)
    password = password_file.read_text(encoding='ascii').strip()
    if not (cluster / 'PG_VERSION').exists():
        command('initdb', '-D', cluster, '-U', args.role, '-A', 'scram-sha-256',
                '--pwfile', password_file, '-E', 'UTF8', '--locale=C', check=True)
    status = command('pg_ctl', '-D', cluster, 'status', capture_output=True)
    if status.returncode not in [0, 3]:
        raise RuntimeError('Could not inspect the existing PostgreSQL cluster')
    if status.returncode == 3:
        server_options = ['-p', str(args.port), '-h', '127.0.0.1']
        if os.name != 'nt':
            server_options += ['-k', str(runtime)]
        quoted = subprocess.list2cmdline(server_options) if os.name == 'nt' else shlex.join(server_options)
        command('pg_ctl', '-D', cluster, '-l', runtime / 'pipeline-postgres.log',
                '-o', quoted, '-w', 'start', check=True)
    env = {**os.environ, 'PGPASSWORD': password}
    connection = ['-h', '127.0.0.1', '-p', str(args.port), '-U', args.role]
    check = command('psql', *connection, '-d', 'postgres', '-tAc',
                    f"SELECT 1 FROM pg_database WHERE datname='{args.database}'",
                    check=True, env=env, capture_output=True, text=True)
    if not check.stdout.strip():
        command('createdb', *connection, args.database, env=env, check=True)
    env_text = f'DATABASE_URL=postgresql+psycopg://{args.role}:{password}@127.0.0.1:{args.port}/{args.database}\n'
    if settings.database_env.exists() and settings.database_env.read_text(encoding='ascii') != env_text:
        raise ValueError('Existing database profile differs; refusing to overwrite it')
    settings.database_env.parent.mkdir(parents=True, exist_ok=True)
    settings.database_env.write_text(env_text, encoding='ascii')
    if os.name != 'nt':
        settings.database_env.chmod(0o600)
    print(f'PostgreSQL ready: 127.0.0.1:{args.port}/{args.database}')


if __name__ == '__main__':
    main()
