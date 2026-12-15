#!/usr/bin/env python3
"""Inspect or explicitly apply the pinned EC2 database migrations."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile


COMMIT = '9e90644ea38f155c77f009b1185cc75642381727'
GOOSE_VERSION = 'v3.29.0'
GOOSE_SHA256 = 'cc56e2f75532a4dd52f5ef2d31db0121e91079a9c2617bc0ad4e04e2d41c228b'
LAST_MIGRATION = 25
ARTIFACT = Path('/usr/local/share/watchbrief/db') / COMMIT
GOOSE = Path('/usr/local/libexec/watchbrief/goose-' + GOOSE_VERSION)
SECRET_DIR = Path('/etc/watchbrief/secrets')
SECRET_NAME = 'watchbrief-migrator-password'
LOCK = Path('/run/lock/watchbrief-db-migration.lock')
TOKEN = re.compile(rb'[A-Za-z0-9_-]{43}\n')
MIGRATION = re.compile(r'([0-9]{6})_[a-z0-9_]+\.sql')


class Rejected(Exception):
    """Safe error without paths, secrets or driver diagnostics."""


def require(condition, reason):
    if not condition:
        raise Rejected(reason)


def safe_directory(path, owner=0, mode=0o755):
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == owner
            and stat.S_IMODE(info.st_mode) == mode, 'artifact_directory_protection')


def artifact_migrations():
    safe_directory(ARTIFACT)
    for path in (ARTIFACT / 'backend', ARTIFACT / 'backend/db',
                 ARTIFACT / 'backend/db/goose'):
        safe_directory(path)
    manifest_path = ARTIFACT / 'manifest.json'
    info = manifest_path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == 0
            and stat.S_IMODE(info.st_mode) == 0o644 and info.st_size <= 1_000_000,
            'artifact_manifest_protection')
    manifest = json.loads(manifest_path.read_bytes())
    require(isinstance(manifest, dict), 'artifact_manifest_format')
    require(manifest.get('format') == 1 and manifest.get('app_commit') == COMMIT
            and manifest.get('last_migration') == LAST_MIGRATION
            and manifest.get('goose_version') == GOOSE_VERSION,
            'artifact_version')
    entries = manifest.get('files')
    require(isinstance(entries, dict), 'artifact_manifest_format')
    paths = sorted((ARTIFACT / 'backend/db/goose').glob('*.sql'))
    require(len(paths) == LAST_MIGRATION, 'migration_count')
    names = []
    for expected_number, path in enumerate(paths, 1):
        info = path.lstat()
        match = MIGRATION.fullmatch(path.name)
        require(match is not None and int(match.group(1)) == expected_number
                and stat.S_ISREG(info.st_mode) and info.st_uid == 0
                and stat.S_IMODE(info.st_mode) == 0o644 and info.st_size <= 1_000_000,
                'migration_file_protection_or_sequence')
        relative = 'backend/db/goose/' + path.name
        content_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        require(entries.get(relative) == content_hash, 'migration_checksum')
        names.append(path.name)
    expected = {name for name in entries if name.startswith('backend/db/goose/')}
    require(expected == {'backend/db/goose/' + name for name in names},
            'migration_manifest_set')
    return paths


def goose_binary():
    info = GOOSE.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == 0
            and stat.S_IMODE(info.st_mode) == 0o755
            and hashlib.sha256(GOOSE.read_bytes()).hexdigest() == GOOSE_SHA256,
            'goose_binary_protection')
    result = subprocess.run([str(GOOSE), '-version'], capture_output=True,
                            text=True, timeout=15,
                            env={'PATH': '/usr/bin:/bin', 'LANG': 'C'})
    require(result.returncode == 0
            and (result.stdout + result.stderr).strip() == 'goose version: ' + GOOSE_VERSION,
            'goose_version')


def read_secret():
    parent = SECRET_DIR.parent
    parent_info = parent.lstat()
    require(stat.S_ISDIR(parent_info.st_mode) and parent_info.st_uid == 0
            and stat.S_IMODE(parent_info.st_mode) == 0o700,
            'secret_parent_protection')
    secret_info = SECRET_DIR.lstat()
    require(stat.S_ISDIR(secret_info.st_mode) and secret_info.st_uid == 0
            and stat.S_IMODE(secret_info.st_mode) == 0o700,
            'secret_directory_protection')
    path = SECRET_DIR / SECRET_NAME
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_uid == 0
                and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1,
                'secret_file_protection')
        password = bytearray(os.read(fd, 128))
    finally:
        os.close(fd)
    require(TOKEN.fullmatch(password) is not None, 'secret_file_format')
    value = password[:-1]
    password[:] = b'\x00' * len(password)
    return value


def lock_file():
    LOCK.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    safe_directory(LOCK.parent, mode=0o755)
    fd = os.open(LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    info = os.fstat(fd)
    require(stat.S_ISREG(info.st_mode) and info.st_uid == 0
            and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1,
            'migration_lock_protection')
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        raise Rejected('migration_already_running') from None
    return fd


def run_psql(password, sql):
    env = {'PATH': '/usr/bin:/bin', 'HOME': '/root', 'LANG': 'C.UTF-8'}
    with tempfile.TemporaryDirectory(prefix='watchbrief-migrate-', dir='/run') as directory:
        os.chmod(directory, 0o700)
        passfile = Path(directory) / 'pgpass'
        with passfile.open('x', encoding='ascii') as output:
            os.chmod(passfile, 0o600)
            output.write('127.0.0.1:5432:watchbrief:watchbrief_migrator:'
                         + password.decode('ascii') + '\n')
        env['PGPASSFILE'] = str(passfile)
        result = subprocess.run(
            ['/usr/bin/psql', '-X', '--no-psqlrc', '--set=ON_ERROR_STOP=1',
             '--tuples-only', '--no-align', '-w', '-h', '127.0.0.1', '-p', '5432',
             '-U', 'watchbrief_migrator', '-d', 'watchbrief', '--command', sql],
            capture_output=True, text=True, timeout=15, env=env,
        )
    require(result.returncode == 0, 'database_read_failed')
    return result.stdout.strip()


def current_state(password):
    identity = run_psql(password, """
      SELECT current_database()='watchbrief' AND current_user='watchbrief_migrator'
        AND EXISTS (SELECT 1 FROM pg_database
          WHERE datname=current_database() AND pg_get_userbyid(datdba)='postgres'
            AND encoding=pg_char_to_encoding('UTF8'))
        AND EXISTS (SELECT 1 FROM pg_namespace
          WHERE nspname='app' AND pg_get_userbyid(nspowner)='watchbrief_migrator');
    """)
    require(identity == 't', 'migration_database_or_schema_owner')
    present = run_psql(password, "SELECT to_regclass('app.goose_db_version') IS NOT NULL;")
    require(present in ('t', 'f'), 'migration_ledger_state')
    if present == 'f':
        relations = run_psql(password, """
          SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
          WHERE n.nspname IN ('app','public') AND c.relkind IN ('r','p','v','m','S','f');
        """)
        require(relations == '0', 'database_without_ledger_is_not_empty')
        version = 0
    else:
        state = run_psql(password, """
          SELECT count(*)::text || '|' || COALESCE(min(version_id), -1)::text || '|'
            || COALESCE(max(version_id), -1)::text || '|'
            || COALESCE(bool_and(is_applied), false)::text
          FROM app.goose_db_version;
        """)
        match = re.fullmatch(r'([0-9]+)\|(-?[0-9]+)\|(-?[0-9]+)\|(true|false)', state)
        require(match is not None, 'migration_ledger_state')
        count, minimum, version = map(int, match.group(1, 2, 3))
        require(count == version + 1 and minimum == 0 and match.group(4) == 'true',
                'migration_ledger_incomplete_or_rolled_back')
    require(0 <= version <= LAST_MIGRATION, 'migration_version_out_of_range')
    return present == 't', version


def run_goose(command, temporary_root='/run'):
    args = [str(GOOSE), '-env=none', '-dir', str(ARTIFACT / 'backend/db/goose'),
            '-table', 'app.goose_db_version', '-timeout', '30s', command]
    env = {
        'PATH': '/usr/bin:/bin', 'HOME': '/root', 'LANG': 'C.UTF-8',
        'GOOSE_DRIVER': 'postgres',
        'GOOSE_DBSTRING': 'host=127.0.0.1 port=5432 dbname=watchbrief '
                          'user=watchbrief_migrator sslmode=disable connect_timeout=5',
    }
    password = read_secret()
    try:
        with tempfile.TemporaryDirectory(prefix='watchbrief-migrate-', dir=temporary_root) as directory:
            os.chmod(directory, 0o700)
            passfile = Path(directory) / 'pgpass'
            with passfile.open('x', encoding='ascii') as output:
                os.chmod(passfile, 0o600)
                output.write('127.0.0.1:5432:watchbrief:watchbrief_migrator:'
                             + password.decode('ascii') + '\n')
            env['PGPASSFILE'] = str(passfile)
            result = subprocess.run(args, capture_output=True, text=True,
                                    timeout=900, env=env, cwd=ARTIFACT)
    finally:
        password[:] = b'\x00' * len(password)
    require(result.returncode == 0, 'migration_failed_inspect_before_retry')
    return result.stdout + result.stderr


def execute(command):
    require(os.geteuid() == 0, 'root_required')
    require(command in ('status', 'version', 'up'), 'command_not_allowed')
    artifact_migrations()
    goose_binary()
    fd = lock_file()
    try:
        password = read_secret()
        try:
            ledger, version = current_state(password)
            if command == 'version':
                return {'operation': 'db_migration_version', 'result': 'verified',
                        'app_commit': COMMIT[:7], 'version': version,
                        'ledger_exists': ledger}
            if command == 'status' and not ledger:
                return {'operation': 'db_migration_status', 'result': 'verified',
                        'app_commit': COMMIT[:7], 'version': 0,
                        'pending_migrations': LAST_MIGRATION}
        finally:
            password[:] = b'\x00' * len(password)
        output = run_goose('up' if command == 'up' else 'status')
        if command == 'up':
            password = read_secret()
            try:
                ledger, version = current_state(password)
            finally:
                password[:] = b'\x00' * len(password)
            require(ledger and version == LAST_MIGRATION, 'migration_not_at_expected_version')
            return {'operation': 'db_migrate', 'result': 'verified',
                    'app_commit': COMMIT[:7], 'version': version,
                    'goose_output': output.strip()}
        return {'operation': 'db_migration_status', 'result': 'verified',
                'app_commit': COMMIT[:7], 'goose_output': output.strip()}
    finally:
        os.close(fd)


def main():
    require(len(sys.argv) == 2 and sys.argv[1] in ('status', 'version', 'up'),
            'command_not_allowed')
    print(json.dumps(execute(sys.argv[1])))


if __name__ == '__main__':
    try:
        main()
    except Rejected as error:
        print(json.dumps({'operation': 'db_migration', 'result': 'rejected',
                          'reason': str(error)}))
        sys.exit(1)
    except (OSError, ValueError, TypeError, subprocess.TimeoutExpired, json.JSONDecodeError):
        print(json.dumps({'operation': 'db_migration', 'result': 'rejected',
                          'reason': 'operation_failed'}))
        sys.exit(1)
