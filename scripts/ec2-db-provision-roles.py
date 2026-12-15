#!/usr/bin/env python3
"""Explicitly create least-privilege DB roles from root-only secret files."""
import argparse
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import tempfile

COMMIT = '9e90644ea38f155c77f009b1185cc75642381727'
ARTIFACT = Path('/usr/local/share/watchbrief/db') / COMMIT
SECRET_DIR = Path('/etc/watchbrief/secrets')
ROLE_FILES = (
    ('watchbrief_api', 'watchbrief-api-password'),
    ('watchbrief_user_creator', 'watchbrief-user-creator-password'),
    ('watchbrief_password_resetter', 'watchbrief-password-resetter-password'),
    ('watchbrief_migrator', 'watchbrief-migrator-password'),
)
TOKEN = re.compile(rb'[A-Za-z0-9_-]{43}\n')


class Rejected(Exception):
    """Fixed safe error; never includes a path, password or SQL diagnostic."""


def require(condition, reason):
    if not condition:
        raise Rejected(reason)


def safe_file(path, owner=0):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_uid == owner
                and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1,
                'secret_file_protection')
        data = os.read(fd, 128)
        require(TOKEN.fullmatch(data) is not None, 'secret_file_format')
        return bytearray(data[:-1])
    finally:
        os.close(fd)


def scram_verifier(password, salt=None, iterations=4096):
    require(TOKEN.fullmatch(password + b'\n') is not None, 'secret_file_format')
    require(4096 <= iterations <= 1_000_000, 'scram_iterations')
    salt = os.urandom(16) if salt is None else salt
    require(16 <= len(salt) <= 64, 'scram_salt')
    salted = hashlib.pbkdf2_hmac('sha256', password, salt, iterations)
    client_key = hmac.new(salted, b'Client Key', hashlib.sha256).digest()
    stored_key = hashlib.sha256(client_key).digest()
    server_key = hmac.new(salted, b'Server Key', hashlib.sha256).digest()
    encode = lambda data: base64.b64encode(data).decode('ascii')
    return f'SCRAM-SHA-256${iterations}:{encode(salt)}${encode(stored_key)}:{encode(server_key)}'


def load_bootstrap_sql(artifact=ARTIFACT, owner=0):
    info = artifact.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == owner
            and not info.st_mode & 0o022, 'artifact_directory_protection')
    manifest_path = artifact / 'manifest.json'
    manifest_info = manifest_path.lstat()
    require(stat.S_ISREG(manifest_info.st_mode) and manifest_info.st_uid == owner
            and stat.S_IMODE(manifest_info.st_mode) == 0o644, 'artifact_manifest_protection')
    manifest = json.loads(manifest_path.read_bytes())
    require(manifest.get('app_commit') == COMMIT and manifest.get('last_migration') == 25
            and manifest.get('goose_version') == 'v3.29.0', 'artifact_version')
    parts = []
    for relative in (
        'backend/db/bootstrap-local-roles.sql',
        'backend/db/provision-generation-worker.sql',
        'backend/db/provision-generation-scheduler.sql',
    ):
        path = artifact / relative
        file_info = path.lstat()
        require(stat.S_ISREG(file_info.st_mode) and file_info.st_uid == owner
                and stat.S_IMODE(file_info.st_mode) == 0o644, 'artifact_sql_protection')
        content = path.read_bytes()
        require(hashlib.sha256(content).hexdigest() == manifest['files'].get(relative),
                'artifact_sql_checksum')
        parts.append(content.decode('utf-8'))
    return '\n'.join(parts)


def runner():
    binary = '/usr/bin/psql'
    require(Path(binary).is_file(), 'psql_missing')
    return ['/usr/sbin/runuser', '-u', 'postgres', '--', binary]


def run_psql(sql, database='watchbrief', single_transaction=True):
    env = {'PATH': '/usr/bin:/bin', 'HOME': '/var/lib/postgresql', 'LANG': 'C.UTF-8'}
    options = ['-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1']
    if single_transaction:
        options.append('--single-transaction')
    result = subprocess.run(runner() + options + ['-d', database],
                            input=sql, capture_output=True, text=True, timeout=45, env=env)
    return result


def preflight():
    query = """SELECT
        (SELECT pg_get_userbyid(datdba)='postgres' AND encoding=pg_char_to_encoding('UTF8')
         FROM pg_database WHERE datname=current_database())::text || '|' ||
        (SELECT count(*) FROM pg_roles WHERE rolname IN
          ('watchbrief_api','watchbrief_user_creator','watchbrief_password_resetter',
           'watchbrief_migrator','watchbrief_worker','watchbrief_scheduler'))::text || '|' ||
        (SELECT count(*) FROM pg_namespace WHERE nspname NOT IN
          ('pg_catalog','information_schema','public') AND nspname NOT LIKE 'pg_toast%')::text || '|' ||
        (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
          WHERE n.nspname NOT IN ('pg_catalog','information_schema')
            AND n.nspname NOT LIKE 'pg_toast%' AND c.relkind IN ('r','p','S','v','m','f'))::text;"""
    result = subprocess.run(runner() + ['-X', '-q', '-A', '-t', '-d', 'watchbrief', '-c', query],
                            capture_output=True, text=True, timeout=15,
                            env={'PATH': '/usr/bin:/bin', 'HOME': '/var/lib/postgresql', 'LANG': 'C.UTF-8'})
    require(result.returncode == 0, 'database_preflight_failed')
    require(result.stdout.strip() == 'true|0|0|0', 'database_not_empty_or_roles_exist')


def verify_auth(values):
    with tempfile.TemporaryDirectory(prefix='watchbrief-db-auth-', dir='/run') as directory:
        os.chmod(directory, 0o700)
        passfile = Path(directory) / 'pgpass'
        with passfile.open('x', encoding='ascii') as output:
            os.chmod(passfile, 0o600)
            for role, _ in ROLE_FILES:
                output.write(f'127.0.0.1:5432:watchbrief:{role}:{values[role].decode("ascii")}\n')
        for role, _ in ROLE_FILES:
            env = {'PATH': '/usr/bin:/bin', 'HOME': '/root', 'LANG': 'C.UTF-8',
                   'PGPASSFILE': str(passfile)}
            auth = subprocess.run(['/usr/bin/psql', '-X', '-q', '-A', '-t', '-w',
                                   '-h', '127.0.0.1', '-p', '5432', '-U', role,
                                   '-d', 'watchbrief', '-c', 'SELECT current_user'],
                                  capture_output=True, text=True, timeout=15, env=env)
            require(auth.returncode == 0 and auth.stdout.strip() == role,
                    'role_authentication_failed')
        api = subprocess.run(['/usr/bin/psql', '-X', '-q', '-A', '-t', '-w',
                              '-v', 'ON_ERROR_STOP=1', '-v', 'VERBOSITY=verbose',
                              '-h', '127.0.0.1', '-p', '5432', '-U', 'watchbrief_api',
                              '-d', 'watchbrief', '-c',
                              'BEGIN; CREATE TABLE app.ec2_permission_probe(id integer); ROLLBACK;'],
                             capture_output=True, text=True, timeout=15,
                             env={'PATH': '/usr/bin:/bin', 'HOME': '/root', 'LANG': 'C.UTF-8',
                                  'PGPASSFILE': str(passfile)})
        require(api.returncode != 0 and '42501' in api.stderr,
                'api_ddl_was_unexpectedly_allowed')
        tables = run_psql("SELECT to_regclass('app.users') IS NOT NULL;")
        require(tables.returncode == 0, 'application_schema_check_failed')
        if tables.stdout.strip() == 't':
            verify_permission_operations(values, passfile)


def ulid():
    alphabet = '0123456789ABCDEFGHJKMNPQRSTVWXYZ'
    value = int.from_bytes(secrets.token_bytes(16), 'big')
    result = ['0'] * 26
    for index in range(25, -1, -1):
        result[index] = alphabet[value & 31]
        value >>= 5
    return ''.join(result)


def verify_permission_operations(values, passfile):
    user_id = ulid()
    api_session = ulid()
    reset_session = ulid()
    login_id = 'ec2_permission_probe_' + secrets.token_hex(12)
    sql = f"""BEGIN;
      SET LOCAL ROLE watchbrief_user_creator;
      INSERT INTO app.users (id, login_id, password_hash)
        VALUES ('{user_id}', '{login_id}', 'fictional-probe-hash');
      RESET ROLE;
      SET LOCAL ROLE watchbrief_api;
      SELECT id FROM app.users WHERE id='{user_id}';
      SELECT id FROM app.auth_sessions LIMIT 0;
      INSERT INTO app.auth_sessions (id, user_id, token_hash)
        VALUES ('{api_session}', '{user_id}', decode(repeat('ab', 32), 'hex'));
      DELETE FROM app.auth_sessions WHERE id='{api_session}';
      INSERT INTO app.auth_sessions (id, user_id, token_hash)
        VALUES ('{reset_session}', '{user_id}', decode(repeat('cd', 32), 'hex'));
      RESET ROLE;
      SET LOCAL ROLE watchbrief_password_resetter;
      SELECT id, login_id FROM app.users WHERE id='{user_id}';
      UPDATE app.users SET password_hash='fictional-updated-hash', updated_at=CURRENT_TIMESTAMP
        WHERE id='{user_id}';
      SELECT user_id FROM app.auth_sessions WHERE user_id='{user_id}';
      DELETE FROM app.auth_sessions WHERE user_id='{user_id}';
      ROLLBACK;"""
    result = run_psql(sql, single_transaction=False)
    require(result.returncode == 0, 'allowed_role_operation_failed')

    role_probe = 'watchbrief_ec2_role_probe_' + secrets.token_hex(8)
    denied = (
        ('watchbrief_api', 'BEGIN; UPDATE app.users SET password_hash=\'x\' WHERE false; ROLLBACK;'),
        ('watchbrief_api', 'BEGIN; CREATE TABLE app.ec2_permission_probe(id integer); ROLLBACK;'),
        ('watchbrief_api',
         "INSERT INTO app.users (id, login_id, password_hash) SELECT '00000000000000000000000000', 'probe', 'x' WHERE false;"),
        ('watchbrief_user_creator', 'SELECT id FROM app.users LIMIT 0;'),
        ('watchbrief_user_creator', 'DELETE FROM app.users WHERE false;'),
        ('watchbrief_user_creator', 'SELECT id FROM app.auth_sessions LIMIT 0;'),
        ('watchbrief_password_resetter',
         "INSERT INTO app.users (id, login_id, password_hash) SELECT '00000000000000000000000000', 'probe', 'x' WHERE false;"),
        ('watchbrief_password_resetter', 'SELECT password_hash FROM app.users LIMIT 0;'),
        ('watchbrief_password_resetter', "UPDATE app.users SET login_id='probe' WHERE false;"),
        ('watchbrief_password_resetter', 'DELETE FROM app.users WHERE false;'),
        ('watchbrief_password_resetter',
         "INSERT INTO app.auth_sessions (id,user_id,token_hash) SELECT '00000000000000000000000000', '00000000000000000000000000', decode(repeat('aa',32),'hex') WHERE false;"),
        ('watchbrief_migrator', f'BEGIN; CREATE ROLE {role_probe} NOLOGIN; ROLLBACK;'),
    )
    for role, statement in denied:
        result = subprocess.run(
            ['/usr/bin/psql', '-X', '-q', '-A', '-t', '-w', '-v', 'ON_ERROR_STOP=1',
             '-v', 'VERBOSITY=verbose',
             '-h', '127.0.0.1', '-p', '5432', '-U', role, '-d', 'watchbrief',
             '-c', statement], capture_output=True, text=True, timeout=15,
            env={'PATH': '/usr/bin:/bin', 'HOME': '/root', 'LANG': 'C.UTF-8',
                 'PGPASSFILE': str(passfile)},
        )
        require(result.returncode != 0 and '42501' in result.stderr,
                'forbidden_role_operation_was_allowed')


def credentials():
    parent = SECRET_DIR.parent
    parent_info = parent.lstat()
    require(stat.S_ISDIR(parent_info.st_mode) and parent_info.st_uid == 0
            and stat.S_IMODE(parent_info.st_mode) == 0o700, 'secret_parent_protection')
    secret_info = SECRET_DIR.lstat()
    require(stat.S_ISDIR(secret_info.st_mode) and secret_info.st_uid == 0
            and stat.S_IMODE(secret_info.st_mode) == 0o700, 'secret_directory_protection')
    values = {}
    for role, filename in ROLE_FILES:
        values[role] = safe_file(SECRET_DIR / filename)
    require(len({bytes(value) for value in values.values()}) == len(values),
            'secret_values_not_distinct')
    return values


def provision():
    require(os.geteuid() == 0, 'root_required')
    sql = load_bootstrap_sql()
    values = credentials()
    try:
        preflight()
        statements = [sql]
        for role, _ in ROLE_FILES:
            verifier = scram_verifier(values[role]).encode('ascii').decode('ascii')
            require("'" not in verifier, 'scram_verifier_format')
            statements.append(f"ALTER ROLE {role} PASSWORD '{verifier}';")
        result = run_psql('\n'.join(statements))
        require(result.returncode == 0, 'role_transaction_failed')
        # Verify TCP/SCRAM and denied DDL; the temporary passfile is on /run, mode 600.
        verify_auth(values)
    finally:
        for value in values.values():
            value[:] = b'\x00' * len(value)
    return True


def check():
    require(os.geteuid() == 0, 'root_required')
    values = credentials()
    try:
        query = """SELECT
          (SELECT count(*) FROM pg_roles WHERE rolname IN
           ('watchbrief_api','watchbrief_user_creator','watchbrief_password_resetter',
            'watchbrief_migrator','watchbrief_worker','watchbrief_scheduler'))::text || '|' ||
          (SELECT count(*) FROM pg_roles WHERE rolname IN
           ('watchbrief_api','watchbrief_user_creator','watchbrief_password_resetter',
            'watchbrief_migrator','watchbrief_worker','watchbrief_scheduler')
            AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolreplication
            AND NOT rolbypassrls AND NOT rolinherit)::text || '|' ||
          (SELECT count(*) FROM pg_roles WHERE rolname IN ('watchbrief_worker','watchbrief_scheduler')
            AND NOT rolcanlogin)::text || '|' ||
          (SELECT count(*) FROM pg_namespace WHERE nspname='app'
             AND pg_get_userbyid(nspowner)='watchbrief_migrator')::text || '|' ||
          (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
             WHERE n.nspname='app' AND c.relname='ec2_permission_probe')::text;"""
        result = subprocess.run(runner() + ['-X', '-q', '-A', '-t', '-d', 'watchbrief', '-c', query],
                                capture_output=True, text=True, timeout=15,
                                env={'PATH': '/usr/bin:/bin', 'HOME': '/var/lib/postgresql', 'LANG': 'C.UTF-8'})
        require(result.returncode == 0 and result.stdout.strip() == '6|6|2|1|0', 'roles_check_failed')
        verify_auth(values)
    finally:
        for value in values.values():
            value[:] = b'\x00' * len(value)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('provision', 'check'))
    args = parser.parse_args()
    try:
        if args.command == 'provision':
            provision()
        else:
            check()
    except Rejected as error:
        result = {'operation': 'db_roles_' + args.command, 'result': 'rejected',
                  'reason': str(error)}
    except (OSError, ValueError, subprocess.TimeoutExpired, json.JSONDecodeError):
        result = {'operation': 'db_roles_' + args.command, 'result': 'rejected',
                  'reason': 'operation_failed'}
    else:
        result = {'operation': 'db_roles_' + args.command, 'result': 'verified'}
    print(json.dumps(result))
    return 0 if result['result'] == 'verified' else 1


if __name__ == '__main__':
    sys.exit(main())
