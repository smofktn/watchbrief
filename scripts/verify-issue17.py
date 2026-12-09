#!/usr/bin/env python3
"""Fresh disposable DB, actual outage/recovery and #17 end-to-end verification.
Never operates on the normal Compose project or its volume. Secrets stay private.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import runpy
import secrets
import shutil
import socket
import sys
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import urllib.parse
from http.cookies import SimpleCookie

ROOT = Path(__file__).resolve().parent.parent


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def main():
    enqueue = sys.argv[1:] == ['--generation-enqueue']
    queue_claim = enqueue or sys.argv[1:] == ['--generation-queue']
    daily = sys.argv[1:] == ['--daily-jobs']
    collection_jobs = sys.argv[1:] == ['--collection-jobs']
    pages = sys.argv[1:] == ['--report-pages']
    home = sys.argv[1:] == ['--home']
    markdown = sys.argv[1:] == ['--report-markdown']
    schedule_delete = sys.argv[1:] == ['--schedule-delete']
    collection_delete = sys.argv[1:] == ['--collection-delete']
    collection_state = sys.argv[1:] == ['--collection-state']
    schedules = collection_delete or collection_state or schedule_delete or sys.argv[1:] == ['--collection-schedules']
    target_delete = sys.argv[1:] == ['--watch-target-delete']
    source_delete = target_delete or sys.argv[1:] == ['--source-delete']
    sources = schedules or source_delete or sys.argv[1:] == ['--collection-sources']
    targets = sources or sys.argv[1:] == ['--collection-targets']
    target_toggle = sys.argv[1:] == ['--watch-target-toggle']
    target_order = target_toggle or sys.argv[1:] == ['--watch-target-order']
    updating = target_order or targets or sys.argv[1:] == ['--collection-update']
    creation = updating or sys.argv[1:] == ['--collection-creation']
    if sys.argv[1:] and not (queue_claim or creation or markdown or pages or daily or collection_jobs or home or target_order):
        raise SystemExit('Unknown verification mode.')
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix='watchbrief-issue17-') as directory:
        stage = Path(directory)
        project = 'watchbrief-verify-' + secrets.token_hex(8)
        db_port = free_port()
        if db_port == 5432:
            raise SystemExit('Refusing the normal DB port.')
        environment = {**os.environ, 'COMPOSE_PROJECT_NAME': project, 'DB_PORT': str(db_port)}
        # Run the normal source paths against private credentials and a fresh volume.
        shutil.copytree(ROOT / 'scripts', stage / 'scripts', ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copy(ROOT / 'compose.yaml', stage / 'compose.yaml')
        (stage / 'backend').mkdir()
        if updating or home:
            shutil.copytree(ROOT / 'backend/db', stage / 'backend/db')
        else:
            (stage / 'backend/db').symlink_to(ROOT / 'backend/db', target_is_directory=True)
        (stage / '.local/bin').mkdir(parents=True)
        for name in ('api', 'user-create', 'password-reset', 'goose'):
            (stage / '.local/bin' / name).symlink_to(ROOT / '.local/bin' / name)
        environment['COMPOSE_FILE'] = str(stage / 'compose.yaml')
        # Resolve asdf in the real repo; the private fixture has no runtime config.
        node_result = subprocess.run(['node', '-p', 'process.execPath'], cwd=ROOT, env=environment,
                                     capture_output=True, text=True, timeout=15)
        if node_result.returncode or not Path(node_result.stdout.strip()).is_file():
            raise SystemExit('Node runtime unavailable; run make runtime-install first.')
        node_binary = node_result.stdout.strip()

        def run(arguments, content=None, expected=0, timeout=300):
            result = subprocess.run(arguments, input=content, cwd=stage, env=environment,
                                    text=True, capture_output=True, timeout=timeout)
            if result.returncode != expected:
                stage_label = ' '.join(line for line in result.stderr.splitlines() if (line.startswith('browser_stage=') or line.startswith('browser_code=') or line.startswith('browser_line=')) and all(c.isalnum() or c in '_=-' for c in line))
                raise AssertionError('Verification command failed: ' + Path(arguments[0]).name + ' ' + stage_label + ' (private output suppressed)')
            return result.stdout

        def script(name, *args):
            return run(['python3', str(stage / 'scripts' / name), *args])

        def compose(*args):
            return run(['docker', 'compose', *args])

        def sql(statement):
            return run(['docker', 'compose', 'exec', '-T', 'postgres', 'psql', '-X', '-qAt', '-U', 'postgres',
                        '-d', 'watchbrief', '-v', 'ON_ERROR_STOP=1'], statement).strip()

        def isolated_goose(*command):
            secret = stage / '.local/watchbrief-migrator-password'
            password = secret.read_text().rstrip('\n')
            migration_env = dict(environment)
            for name in list(migration_env):
                if name.startswith('PG') or name.startswith('GOOSE_'):
                    del migration_env[name]
            with tempfile.NamedTemporaryFile(mode='w', dir=stage / '.local', prefix='verify-pgpass-') as passfile:
                escaped = password.replace('\\', '\\\\').replace(':', '\\:')
                passfile.write(f"127.0.0.1:{db_port}:watchbrief:watchbrief_migrator:{escaped}\n")
                passfile.flush()
                migration_env.update({
                    'PGPASSFILE': passfile.name,
                    'GOOSE_DRIVER': 'postgres',
                    'GOOSE_DBSTRING': f'host=127.0.0.1 port={db_port} dbname=watchbrief user=watchbrief_migrator sslmode=disable connect_timeout=5',
                })
                result = subprocess.run([str(stage / '.local/bin/goose'), '-env=none', '-dir', str(stage / 'backend/db/goose'),
                                         '-table', 'app.goose_db_version', '-timeout', '30s', *command],
                                        cwd=stage, env=migration_env, capture_output=True, text=True, timeout=60)
            if result.returncode:
                raise AssertionError('Isolated Goose verification step failed.')

        def normal_db_state():
            result = run(['docker', 'ps', '-a', '--filter', 'label=com.docker.compose.project=watchbrief-local', '--format', '{{.ID}}'])
            ids = result.split()
            if not ids:
                return ''
            return run(['docker', 'inspect', '--format', '{{.Id}} {{.State.Running}} {{.State.StartedAt}}', *ids])

        normal_before = normal_db_state()
        process = None
        try:
            script('prepare-postgres.py')
            compose('up', '-d', '--wait', 'postgres')
            identity = json.loads(compose('ps', '--format', 'json'))
            assert identity['Project'] == project and identity['Service'] == 'postgres'
            script('bootstrap-postgres-roles.py')
            if updating:
                # Exercise the additive upgrade on real version-9 rows as well as a fresh schema.
                upgrades = {p: p.read_text() for p in (stage / 'backend/db/goose').glob('*.sql') if int(p.name.split('_')[0]) >= 10}
                for p in upgrades:
                    p.unlink()
                script('migrate-postgres.py', 'up')
                sql("INSERT INTO app.users(id,login_id,password_hash) VALUES ('00000000000000000000000021','verify_upgrade','upgrade-placeholder');"
                    "INSERT INTO app.collections(id,user_id,name,research_instruction,initial_lookback_mode) VALUES ('00000000000000000000000022','00000000000000000000000021','架空の移行前設定','移行前の架空方針','ai');"
                    "INSERT INTO app.collection_creation_requests(user_id,request_key,input_digest,collection_id) VALUES ('00000000000000000000000021','00112233-4455-4677-8899-aabbccddeeff',decode(repeat('ab',32),'hex'),'00000000000000000000000022');")
                saved_collection = sql("SELECT to_jsonb(c)::text FROM app.collections c")
                saved_request = sql("SELECT to_jsonb(r)::text FROM app.collection_creation_requests r")
                # Apply version 10 first, then verify version 11 preserves existing settings and requests.
                for p, content in upgrades.items():
                    if int(p.name.split('_')[0]) == 10:
                        p.write_text(content)
                script('migrate-postgres.py', 'up')
                assert sql("SELECT (to_jsonb(c)-'version')::text FROM app.collections c") == saved_collection
                assert sql("SELECT version FROM app.collections") == '1'
                assert sql("SELECT to_jsonb(r)::text FROM app.collection_creation_requests r") == saved_request
                sql("INSERT INTO app.collection_update_requests(user_id,request_key,collection_id,input_digest,result_version) VALUES ('00000000000000000000000021','00112233-4455-4677-8899-aabbccddeeff','00000000000000000000000022',decode(repeat('cd',32),'hex'),2);")
                saved_v10 = {table: sql('SELECT to_jsonb(t)::text FROM app.' + table + ' t') for table in ('collections', 'collection_creation_requests', 'collection_update_requests')}
                for version in sorted({int(p.name.split('_')[0]) for p in upgrades if int(p.name.split('_')[0]) > 10}):
                    for p, content in upgrades.items():
                        if int(p.name.split('_')[0]) == version:
                            p.write_text(content)
                    script('migrate-postgres.py', 'up')
                    assert all(sql('SELECT to_jsonb(t)::text FROM app.' + table + ' t') == value for table, value in saved_v10.items())
                    if version == 12:
                        sql("INSERT INTO app.collection_schedules(id,collection_id,cron_expression) VALUES ('00000000000000000000000025','00000000000000000000000022','0 7 * * *');")
                        saved_v10['collection_schedules'] = sql('SELECT to_jsonb(t)::text FROM app.collection_schedules t')
                    if version == 11:
                        sql("INSERT INTO app.watch_targets(id,collection_id,name) VALUES ('00000000000000000000000023','00000000000000000000000022','架空の移行対象'); INSERT INTO app.information_sources(id,watch_target_id,name,url) VALUES ('00000000000000000000000024','00000000000000000000000023','架空の既存情報源','https://example.com/original');")
                        saved_v10.update({table: sql('SELECT to_jsonb(t)::text FROM app.' + table + ' t') for table in ('watch_targets','information_sources')})
                sql("DELETE FROM app.collection_update_requests; DELETE FROM app.collection_creation_requests; DELETE FROM app.collections; DELETE FROM app.users;")
                print('Version 9 to 10 and 10 to current: existing settings/creation/update records preserved: passed', flush=True)
            script('migrate-postgres.py', 'up')
            script('migrate-postgres.py', 'up')
            expected_version = max(int(path.name.split('_')[0]) for path in (ROOT / 'backend/db/goose').glob('*.sql'))
            assert sql('SELECT max(version_id) FROM app.goose_db_version WHERE is_applied') == str(expected_version)
            script('verify-postgres-schema.py')
            if home:
                assert sql("SELECT has_column_privilege('watchbrief_api','app.collections','display_order','UPDATE')") == 't'
                assert sql("SELECT has_column_privilege('watchbrief_api','app.collections','version','UPDATE')") == 't'
                assert sql("SELECT has_column_privilege('watchbrief_api','app.collections','updated_at','UPDATE')") == 't'
                isolated_goose('down-to', '14')
                assert sql('SELECT max(version_id) FROM app.goose_db_version WHERE is_applied') == '14'
                isolated_goose('down')
                assert sql('SELECT max(version_id) FROM app.goose_db_version WHERE is_applied') == '13'
                assert sql("SELECT has_column_privilege('watchbrief_api','app.collections','display_order','UPDATE')") == 'f'
                assert sql("SELECT has_column_privilege('watchbrief_api','app.collections','version','UPDATE')") == 't'
                assert sql("SELECT has_column_privilege('watchbrief_api','app.collections','updated_at','UPDATE')") == 't'
                isolated_goose('up-to', '14')
                assert sql('SELECT max(version_id) FROM app.goose_db_version WHERE is_applied') == '14'
                assert sql("SELECT has_column_privilege('watchbrief_api','app.collections','display_order','UPDATE')") == 't'
                isolated_goose('up-to', str(expected_version))
                assert sql('SELECT max(version_id) FROM app.goose_db_version WHERE is_applied') == str(expected_version)
                print('Collection order migration 14 Up/Down: dedicated display_order grant removed/restored; existing version/updated_at grants retained; schema restored through detected latest version: passed', flush=True)
            if target_order:
                isolated_goose('down-to', '15')
                assert sql('SELECT max(version_id) FROM app.goose_db_version WHERE is_applied') == '15'
                assert sql("SELECT has_column_privilege('watchbrief_api','app.watch_targets','name','UPDATE')") == 't'
                assert sql("SELECT has_column_privilege('watchbrief_api','app.watch_targets','instruction','UPDATE')") == 't'
                assert sql("SELECT has_column_privilege('watchbrief_api','app.watch_targets','updated_at','UPDATE')") == 't'
                assert sql("SELECT has_column_privilege('watchbrief_api','app.watch_targets','display_order','UPDATE')") == 't'
                isolated_goose('down')
                assert sql('SELECT max(version_id) FROM app.goose_db_version WHERE is_applied') == '14'
                assert sql("SELECT has_column_privilege('watchbrief_api','app.watch_targets','display_order','UPDATE')") == 'f'
                for column in ('name', 'instruction', 'updated_at'):
                    assert sql("SELECT has_column_privilege('watchbrief_api','app.watch_targets','" + column + "','UPDATE')") == 't'
                sql("BEGIN; SET LOCAL ROLE watchbrief_api; UPDATE app.watch_targets SET name=name, instruction=instruction, updated_at=updated_at WHERE false; ROLLBACK;")
                denial = subprocess.run(['docker', 'compose', 'exec', '-T', 'postgres', 'psql', '-X', '-qAt', '-U', 'postgres', '-d', 'watchbrief', '-v', 'ON_ERROR_STOP=1', '-v', 'VERBOSITY=sqlstate'],
                                        input='BEGIN; SET LOCAL ROLE watchbrief_api; UPDATE app.watch_targets SET display_order=display_order WHERE false; ROLLBACK;', text=True, capture_output=True, cwd=stage, env=environment)
                assert denial.returncode != 0 and '42501' in denial.stderr
                isolated_goose('up-to', '15')
                assert sql('SELECT max(version_id) FROM app.goose_db_version WHERE is_applied') == '15'
                assert sql("SELECT has_column_privilege('watchbrief_api','app.watch_targets','display_order','UPDATE')") == 't'
                sql("BEGIN; SET LOCAL ROLE watchbrief_api; UPDATE app.watch_targets SET display_order=display_order WHERE false; ROLLBACK;")
                isolated_goose('up-to', str(expected_version))
                assert sql('SELECT max(version_id) FROM app.goose_db_version WHERE is_applied') == str(expected_version)
                print('WatchTarget order migration 15 Up/Down: existing name/instruction/updated_at UPDATE retained; display_order only removed/restored and exercised; latest version restored: passed', flush=True)
            if target_toggle:
                isolated_goose('down-to', '16')
                assert sql('SELECT max(version_id) FROM app.goose_db_version WHERE is_applied') == '16'
                for column in ('name', 'instruction', 'updated_at', 'display_order', 'enabled'):
                    assert sql("SELECT has_column_privilege('watchbrief_api','app.watch_targets','" + column + "','UPDATE')") == 't'
                isolated_goose('down')
                assert sql('SELECT max(version_id) FROM app.goose_db_version WHERE is_applied') == '15'
                assert sql("SELECT has_column_privilege('watchbrief_api','app.watch_targets','enabled','UPDATE')") == 'f'
                for column in ('name', 'instruction', 'updated_at', 'display_order'):
                    assert sql("SELECT has_column_privilege('watchbrief_api','app.watch_targets','" + column + "','UPDATE')") == 't'
                sql("BEGIN; SET LOCAL ROLE watchbrief_api; UPDATE app.watch_targets SET name=name, instruction=instruction, updated_at=updated_at, display_order=display_order WHERE false; ROLLBACK;")
                denial = subprocess.run(['docker', 'compose', 'exec', '-T', 'postgres', 'psql', '-X', '-qAt', '-U', 'postgres', '-d', 'watchbrief', '-v', 'ON_ERROR_STOP=1', '-v', 'VERBOSITY=sqlstate'],
                                        input='BEGIN; SET LOCAL ROLE watchbrief_api; UPDATE app.watch_targets SET enabled=enabled WHERE false; ROLLBACK;', text=True, capture_output=True, cwd=stage, env=environment)
                assert denial.returncode != 0 and '42501' in denial.stderr
                isolated_goose('up-to', '16')
                assert sql('SELECT max(version_id) FROM app.goose_db_version WHERE is_applied') == '16'
                assert sql("SELECT has_column_privilege('watchbrief_api','app.watch_targets','enabled','UPDATE')") == 't'
                sql("BEGIN; SET LOCAL ROLE watchbrief_api; UPDATE app.watch_targets SET enabled=enabled WHERE false; ROLLBACK;")
                isolated_goose('up-to', str(expected_version))
                assert sql('SELECT max(version_id) FROM app.goose_db_version WHERE is_applied') == str(expected_version)
                print('WatchTarget enabled migration 16 Up/Down: only enabled UPDATE added/removed; content/order privileges retained and exercised; latest version restored: passed', flush=True)
            if source_delete:
                isolated_goose('down-to', '17')
                assert sql('SELECT max(version_id) FROM app.goose_db_version WHERE is_applied') == '17'
                assert sql("SELECT has_table_privilege('watchbrief_api','app.information_sources','DELETE')") == 't'
                isolated_goose('down')
                assert sql('SELECT max(version_id) FROM app.goose_db_version WHERE is_applied') == '16'
                assert sql("SELECT has_table_privilege('watchbrief_api','app.information_sources','DELETE')") == 'f'
                assert sql("SELECT has_column_privilege('watchbrief_api','app.information_sources','id','INSERT')") == 't'
                assert sql("SELECT has_column_privilege('watchbrief_api','app.information_sources','watch_target_id','INSERT')") == 't'
                for column in ('name', 'url', 'instruction', 'updated_at'):
                    assert sql("SELECT has_column_privilege('watchbrief_api','app.information_sources','" + column + "','UPDATE')") == 't'
                sql("BEGIN; SET LOCAL ROLE watchbrief_api; INSERT INTO app.information_sources(id,watch_target_id,name,url,instruction) SELECT '01ARZ3NDEKTSV4RRFFQ69G5FA0', id, '架空', 'https://example.com', '' FROM app.watch_targets WHERE false; UPDATE app.information_sources SET name=name,url=url,instruction=instruction,updated_at=updated_at WHERE false; ROLLBACK;")
                denial = subprocess.run(['docker', 'compose', 'exec', '-T', 'postgres', 'psql', '-X', '-qAt', '-U', 'postgres', '-d', 'watchbrief', '-v', 'ON_ERROR_STOP=1', '-v', 'VERBOSITY=sqlstate'],
                                        input='BEGIN; SET LOCAL ROLE watchbrief_api; DELETE FROM app.information_sources WHERE false; ROLLBACK;', text=True, capture_output=True, cwd=stage, env=environment)
                assert denial.returncode != 0 and '42501' in denial.stderr
                isolated_goose('up-to', '17')
                assert sql('SELECT max(version_id) FROM app.goose_db_version WHERE is_applied') == '17'
                assert sql("SELECT has_table_privilege('watchbrief_api','app.information_sources','DELETE')") == 't'
                sql('BEGIN; SET LOCAL ROLE watchbrief_api; DELETE FROM app.information_sources WHERE false; ROLLBACK;')
                isolated_goose('up-to', str(expected_version))
                assert sql('SELECT max(version_id) FROM app.goose_db_version WHERE is_applied') == str(expected_version)
                print('InformationSource DELETE migration 17 Down/Up: only DELETE removed/restored; existing INSERT/UPDATE grants retained and exercised; latest migration restored: passed', flush=True)
            if schedule_delete:
                isolated_goose('down-to', '18')
                assert sql("SELECT has_table_privilege('watchbrief_api','app.collection_schedules','DELETE')") == 't'
                isolated_goose('down')
                assert sql('SELECT max(version_id) FROM app.goose_db_version WHERE is_applied') == '17'
                assert sql("SELECT has_table_privilege('watchbrief_api','app.collection_schedules','DELETE')") == 'f'
                for column in ('id', 'collection_id', 'cron_expression'):
                    assert sql("SELECT has_column_privilege('watchbrief_api','app.collection_schedules','" + column + "','INSERT')") == 't'
                for column in ('cron_expression', 'updated_at'):
                    assert sql("SELECT has_column_privilege('watchbrief_api','app.collection_schedules','" + column + "','UPDATE')") == 't'
                assert sql("SELECT has_table_privilege('watchbrief_api','app.information_sources','DELETE')") == 't'
                sql("BEGIN; SET LOCAL ROLE watchbrief_api; INSERT INTO app.collection_schedules(id,collection_id,cron_expression) SELECT '00000000000000000000109998',id,'0 7 * * *' FROM app.collections WHERE false; UPDATE app.collection_schedules SET cron_expression=cron_expression,updated_at=updated_at WHERE false; ROLLBACK;")
                denial = subprocess.run(['docker', 'compose', 'exec', '-T', 'postgres', 'psql', '-X', '-qAt', '-U', 'postgres', '-d', 'watchbrief', '-v', 'ON_ERROR_STOP=1', '-v', 'VERBOSITY=sqlstate'], input='BEGIN; SET LOCAL ROLE watchbrief_api; DELETE FROM app.collection_schedules WHERE false; ROLLBACK;', text=True, capture_output=True, cwd=stage, env=environment)
                assert denial.returncode != 0 and '42501' in denial.stderr
                isolated_goose('up-to', '18')
                sql('BEGIN; SET LOCAL ROLE watchbrief_api; DELETE FROM app.collection_schedules WHERE false; ROLLBACK;')
                isolated_goose('up-to', str(expected_version))
                assert sql('SELECT max(version_id) FROM app.goose_db_version WHERE is_applied') == str(expected_version)
                print('Schedule DELETE migration 18 Down/Up: DELETE only removed/restored, prior INSERT/UPDATE and source DELETE retained, latest restored: passed', flush=True)
            if target_delete:
                isolated_goose('down-to', '19')
                assert sql("SELECT has_table_privilege('watchbrief_api','app.watch_targets','DELETE')") == 't'
                isolated_goose('down')
                assert sql('SELECT max(version_id) FROM app.goose_db_version WHERE is_applied') == '18'
                assert sql("SELECT has_table_privilege('watchbrief_api','app.watch_targets','DELETE')") == 'f'
                for column in ('name', 'instruction', 'display_order', 'enabled', 'updated_at'):
                    assert sql("SELECT has_column_privilege('watchbrief_api','app.watch_targets','" + column + "','UPDATE')") == 't'
                for table in ('information_sources', 'collection_schedules'):
                    assert sql("SELECT has_table_privilege('watchbrief_api','app." + table + "','DELETE')") == 't'
                sql("BEGIN; SET LOCAL ROLE watchbrief_api; INSERT INTO app.watch_targets(id,collection_id,name,instruction,enabled) SELECT '00000000000000000000112998',id,'架空','',true FROM app.collections WHERE false; UPDATE app.watch_targets SET name=name,instruction=instruction,display_order=display_order,enabled=enabled,updated_at=updated_at WHERE false; ROLLBACK;")
                denial = subprocess.run(['docker', 'compose', 'exec', '-T', 'postgres', 'psql', '-X', '-qAt', '-U', 'postgres', '-d', 'watchbrief', '-v', 'ON_ERROR_STOP=1', '-v', 'VERBOSITY=sqlstate'], input='BEGIN; SET LOCAL ROLE watchbrief_api; DELETE FROM app.watch_targets WHERE false; ROLLBACK;', text=True, capture_output=True, cwd=stage, env=environment)
                assert denial.returncode != 0 and '42501' in denial.stderr
                isolated_goose('up-to', '19')
                sql('BEGIN; SET LOCAL ROLE watchbrief_api; DELETE FROM app.watch_targets WHERE false; ROLLBACK;')
                isolated_goose('up-to', str(expected_version))
                assert sql('SELECT max(version_id) FROM app.goose_db_version WHERE is_applied') == str(expected_version)
                print('WatchTarget DELETE migration 19 Down/Up: DELETE only removed/restored, prior target INSERT/UPDATE/order/state and source/Schedule DELETE retained, latest restored: passed', flush=True)
            if enqueue:
                assert sql("SELECT rolcanlogin::text FROM pg_roles WHERE rolname='watchbrief_scheduler'") == 'false'
                isolated_goose('down-to', '22')
                assert sql("SELECT has_column_privilege('watchbrief_scheduler','app.generation_jobs','id','INSERT')") == 'f'
                sql("BEGIN; SET LOCAL ROLE watchbrief_scheduler; DO $$ BEGIN BEGIN SELECT id FROM app.collections; RAISE EXCEPTION 'unexpected SELECT'; EXCEPTION WHEN insufficient_privilege THEN NULL; END; END $$; ROLLBACK;")
                isolated_goose('up-to', str(expected_version))
                assert sql("SELECT has_column_privilege('watchbrief_scheduler','app.generation_jobs','id','INSERT')") == 't'
                assert sql("SELECT has_column_privilege('watchbrief_worker','app.generation_jobs','status','UPDATE')") == 't'
                assert sql("SELECT has_column_privilege('watchbrief_api','app.generation_jobs','id','INSERT')") == 'f'
                isolated_goose('down-to', '23')
                assert sql("SELECT has_column_privilege('watchbrief_worker','app.reports','body_markdown','INSERT')") == 'f'
                assert sql("SELECT has_column_privilege('watchbrief_worker','app.generation_attempts','failure_type','UPDATE')") == 'f'
                assert sql("SELECT has_column_privilege('watchbrief_worker','app.generation_attempts','heartbeat_at','SELECT')") == 'f'
                isolated_goose('up-to', str(expected_version))
                assert sql("SELECT has_column_privilege('watchbrief_worker','app.reports','body_markdown','INSERT')") == 't'
                assert sql("SELECT has_column_privilege('watchbrief_worker','app.generation_attempts','failure_type','UPDATE')") == 't'
                assert sql("SELECT has_column_privilege('watchbrief_worker','app.generation_attempts','heartbeat_at','UPDATE')") == 't'
                assert sql("SELECT has_column_privilege('watchbrief_worker','app.generation_attempts','heartbeat_at','SELECT')") == 't'
                assert sql("SELECT has_column_privilege('watchbrief_worker','app.reports','body_markdown','SELECT')") == 'f'
                isolated_goose('down-to', '24')
                assert sql("SELECT has_column_privilege('watchbrief_worker','app.generation_attempts','failure_type','SELECT')") == 'f'
                sql("BEGIN; SET LOCAL ROLE watchbrief_worker; DO $$ BEGIN BEGIN SELECT failure_type FROM app.generation_attempts; RAISE EXCEPTION 'unexpected failure read'; EXCEPTION WHEN insufficient_privilege THEN NULL; END; END $$; ROLLBACK;")
                assert sql("SELECT has_column_privilege('watchbrief_worker','app.generation_attempts','failure_type','UPDATE')") == 't'
                isolated_goose('up-to', str(expected_version))
                assert sql("SELECT has_column_privilege('watchbrief_worker','app.generation_attempts','failure_type','SELECT')") == 't'
                assert sql("SELECT has_column_privilege('watchbrief_api','app.generation_attempts','failure_type','UPDATE')") == 'f'
                print('Worker migration25 Down/Up: failure classification SELECT removed/restored; UPDATE and API boundary preserved: passed', flush=True)
                print('Scheduler migration23 and Worker migration24 Down/Up; default NOLOGIN and API/Worker grants preserved: passed', flush=True)
            if queue_claim:
                assert sql("SELECT rolcanlogin::text FROM pg_roles WHERE rolname='watchbrief_worker'") == 'false'
                isolated_goose('down-to', '21')
                assert sql("SELECT has_column_privilege('watchbrief_worker','app.generation_jobs','status','UPDATE')") == 'f'
                sql("BEGIN; SET LOCAL ROLE watchbrief_worker; DO $$ BEGIN BEGIN UPDATE app.generation_jobs SET status=status WHERE false; RAISE EXCEPTION 'unexpected claim privilege'; EXCEPTION WHEN insufficient_privilege THEN NULL; END; END $$; ROLLBACK;")
                assert sql("SELECT has_column_privilege('watchbrief_api','app.collections','enabled','UPDATE')") == 't'
                isolated_goose('up-to', str(expected_version))
                assert sql("SELECT has_column_privilege('watchbrief_worker','app.generation_jobs','status','UPDATE')") == 't'
                assert sql("SELECT has_column_privilege('watchbrief_worker','app.collections','version','UPDATE')") == 'f'
                assert sql("SELECT has_column_privilege('watchbrief_worker','app.reports','body_markdown','SELECT')") == 'f'
                assert sql("SELECT has_column_privilege('watchbrief_api','app.generation_jobs','status','UPDATE')") == 'f'
                print('Queue migration22 Down/Up: Worker claim removed/restored, API/config/history privileges preserved; default NOLOGIN: passed', flush=True)
            if collection_delete:
                isolated_goose('down-to', '20')
                assert sql("SELECT has_table_privilege('watchbrief_api','app.collections','DELETE')") == 'f'
                sql("BEGIN; SET LOCAL ROLE watchbrief_api; DO $$ BEGIN BEGIN DELETE FROM app.collections WHERE false; RAISE EXCEPTION 'unexpected DELETE grant'; EXCEPTION WHEN insufficient_privilege THEN NULL; END; END $$; ROLLBACK;")
                for column in ('name', 'enabled', 'version', 'display_order', 'updated_at'):
                    assert sql("SELECT has_column_privilege('watchbrief_api','app.collections','" + column + "','UPDATE')") == 't'
                isolated_goose('up-to', str(expected_version))
                assert sql("SELECT has_table_privilege('watchbrief_api','app.collections','DELETE')") == 't'
                for operation in ('SELECT', 'INSERT'):
                    assert sql("SELECT has_table_privilege('watchbrief_api','app.collection_delete_requests','" + operation + "')") == 't'
                for operation in ('UPDATE', 'DELETE'):
                    assert sql("SELECT has_table_privilege('watchbrief_api','app.collection_delete_requests','" + operation + "')") == 'f'
                print('Collection deletion migration21 Down/Up: only new privileges removed/restored; previous settings/state/order privileges retained: passed', flush=True)
            if collection_state:
                isolated_goose('down-to', '20')
                assert sql("SELECT has_column_privilege('watchbrief_api','app.collections','enabled','UPDATE')") == 't'
                isolated_goose('down')
                assert sql('SELECT max(version_id) FROM app.goose_db_version WHERE is_applied') == '19'
                assert sql("SELECT has_column_privilege('watchbrief_api','app.collections','enabled','UPDATE')") == 'f'
                for column in ('name', 'research_instruction', 'initial_lookback_mode', 'initial_lookback_days', 'display_order', 'version', 'updated_at'):
                    assert sql("SELECT has_column_privilege('watchbrief_api','app.collections','" + column + "','UPDATE')") == 't'
                for table in ('watch_targets', 'information_sources', 'collection_schedules'):
                    assert sql("SELECT has_table_privilege('watchbrief_api','app." + table + "','DELETE')") == 't'
                sql("BEGIN; SET LOCAL ROLE watchbrief_api; UPDATE app.collections SET name=name,research_instruction=research_instruction,initial_lookback_mode=initial_lookback_mode,initial_lookback_days=initial_lookback_days,display_order=display_order,version=version,updated_at=updated_at WHERE false; ROLLBACK;")
                denial = subprocess.run(['docker', 'compose', 'exec', '-T', 'postgres', 'psql', '-X', '-qAt', '-U', 'postgres', '-d', 'watchbrief', '-v', 'ON_ERROR_STOP=1', '-v', 'VERBOSITY=sqlstate'], input='BEGIN; SET LOCAL ROLE watchbrief_api; UPDATE app.collections SET enabled=false WHERE false; ROLLBACK;', text=True, capture_output=True, cwd=stage, env=environment)
                assert denial.returncode != 0 and '42501' in denial.stderr
                isolated_goose('up-to', '20')
                sql('BEGIN; SET LOCAL ROLE watchbrief_api; UPDATE app.collections SET enabled=false WHERE false; ROLLBACK;')
                assert sql("SELECT has_column_privilege('watchbrief_api','app.collections','enabled','INSERT')") == 'f'
                isolated_goose('up-to', str(expected_version))
                assert sql('SELECT max(version_id) FROM app.goose_db_version WHERE is_applied') == str(expected_version)
                print('Collection enabled migration 20 Down/Up: only enabled UPDATE removed/restored; prior config/order/delete privileges and enabled INSERT denial retained: passed', flush=True)
            # Extend the normal constraint suite with DDL and role-management denials.
            for role in ('watchbrief_api', 'watchbrief_user_creator', 'watchbrief_password_resetter', 'watchbrief_migrator'):
                statements = ['CREATE ROLE forbidden_verification;']
                if role != 'watchbrief_migrator':
                    statements += ['CREATE TABLE app.forbidden_verification(id int);']
                if role == 'watchbrief_api':
                    statements += ['UPDATE app.collection_order_requests SET input_digest=input_digest WHERE false;',
                                   'DELETE FROM app.collection_order_requests WHERE false;']
                for statement in statements:
                    result = subprocess.run(['docker', 'compose', 'exec', '-T', 'postgres', 'psql', '-X', '-qAt', '-U', 'postgres', '-d', 'watchbrief', '-v', 'ON_ERROR_STOP=1', '-v', 'VERBOSITY=sqlstate'],
                                            input=f'BEGIN; SET LOCAL ROLE {role}; {statement} ROLLBACK;', text=True, capture_output=True, cwd=stage, env=environment)
                    assert result.returncode and '42501' in result.stderr, 'Privilege denial missing'
            print('Fresh bootstrap, all migrations, repeat migration and DB constraints/privileges: passed', flush=True)
            terminal = runpy.run_path(str(stage / 'scripts/verify-user-create.py'))['run_terminal']
            # The helper inherits the process environment, including the private port.
            os.environ['DB_PORT'] = environment['DB_PORT']
            passwords = ['Verification-' + secrets.token_urlsafe(24) for _ in range(3)]
            logins = ['verify_e2e_owner', 'verify_e2e_other']

            def cli(binary, login, password, success=True):
                terminal.__globals__['BINARY'] = stage / '.local/bin' / binary
                status, output = terminal(login, password, password)
                assert (status == 0) == success, 'CLI result incorrect'
                if not success:
                    assert '結果を確認できません' in output
                for forbidden in ('127.0.0.1', '5432', 'postgresql://', 'password_hash', 'SQLSTATE', *passwords):
                    assert forbidden not in output, 'Private CLI output'

            for login, password in zip(logins, passwords):
                cli('user-create', login, password)
                for seed in ('seed-collections.py', 'seed-daily-jobs.py' if daily else 'seed-report-pages.py' if pages else 'seed-reports.py'):
                    script(seed, '--login-id', login)
                    script(seed, '--login-id', login)
                if collection_jobs and login == logins[0]:
                    owner = sql("SELECT id FROM app.users WHERE login_id='"+login+"'")
                    selected_collection = sql("SELECT id FROM app.collections WHERE user_id='"+owner+"' AND name='架空コレクション' ORDER BY display_order,id LIMIT 1")
                    daily_seed = runpy.run_path(str(stage / 'scripts/seed-daily-jobs.py'))
                    _, browser_rows = daily_seed['fixture_rows'](owner, 4, selected_collection, '架空コレクション')
                    literal = daily_seed['original']['literal']
                    sql('BEGIN;'+''.join('INSERT INTO app.'+table+'('+','.join(row)+') VALUES ('+','.join(literal(v) for v in row.values())+');' for table,row in browser_rows)+'COMMIT;')
            ids = json.loads(sql("SELECT json_object_agg(u.login_id,json_build_object('collection',c.id,'report',r.id)) FROM app.users u JOIN app.generation_jobs j ON j.user_id=u.id JOIN app.collections c ON c.id=j.collection_id JOIN app.generation_attempts a ON a.generation_job_id=j.id JOIN app.reports r ON r.generation_attempt_id=a.id"))
            markdown_history = None
            if markdown:
                # Separate namespace; existing v3 successful history remains byte-for-byte intact.
                historical_tables = ('generation_jobs','generation_attempts','reports','report_target_results','report_facts','report_sources','fact_sources','report_source_failures')
                existing_history = {table: sql("SELECT coalesce(json_agg(t ORDER BY id)::text,'[]') FROM app."+table+' t') for table in historical_tables}
                for login in logins:
                    script('seed-markdown-reports.py', '--login-id', login)
                    script('seed-markdown-reports.py', '--login-id', login)
                for table, content in existing_history.items():
                    for row in json.loads(content):
                        assert json.loads(sql("SELECT to_jsonb(t)::text FROM app."+table+" t WHERE id='"+row['id']+"'")) == row
                rows = runpy.run_path(str(stage / 'scripts/seed-markdown-reports.py'))['fixture_rows']
                for login in logins:
                    owner = sql("SELECT id FROM app.users WHERE login_id='"+login+"'")
                    ids[login]['markdown_report'] = rows(owner)[0]['report']
                markdown_history = {table: sql("SELECT coalesce(json_agg(t ORDER BY id)::text,'[]') FROM app."+table+' t') for table in historical_tables}
            api_port, web_port = free_port(), free_port()
            origin = f'http://127.0.0.1:{web_port}'
            environment.update(API_ADDR=f'127.0.0.1:{api_port}', APP_ORIGIN=origin,
                               API_PASSWORD_FILE=str(stage / '.local/watchbrief-api-password'))
            logs = stage / '.local/api.log'
            with logs.open('w+b') as output:
                process = subprocess.Popen([str(stage / '.local/bin/api')], cwd=stage / 'backend', env=environment, stdout=output, stderr=output)
                for _ in range(200):
                    assert process.poll() is None, 'API startup failed'
                    if 'api_started' in logs.read_text():
                        break
                    time.sleep(.05)
                else:
                    raise AssertionError('API startup timeout')
                tokens = []
                responses = []
                auth_marker = 'Bearer ' + secrets.token_urlsafe(24)

                def request(path, token=None, data=None, supplied_origin=origin, extra_headers=None, method=None, raw_body=None):
                    headers = {'Authorization': auth_marker}
                    if token:
                        headers['Cookie'] = 'watchbrief_session=' + token
                    if supplied_origin:
                        headers['Origin'] = supplied_origin
                    if data is not None or raw_body is not None:
                        headers['Content-Type'] = 'application/json'
                    headers.update(extra_headers or {})
                    encoded = raw_body if raw_body is not None else (None if data is None else json.dumps(data).encode())
                    req = urllib.request.Request(f'http://127.0.0.1:{api_port}' + path,
                                                 data=encoded, headers=headers, method=method)
                    try:
                        response = urllib.request.urlopen(req, timeout=20)
                    except urllib.error.HTTPError as error:
                        response = error
                    with response:
                        body = response.read()
                        if response.status >= 400:
                            responses.append(body.decode())
                        return response.status, response.headers, body

                def login(index=0, password=None, login_id=None):
                    status, headers, _ = request('/api/login', data={'login_id': login_id or logins[index], 'password': password or passwords[index]})
                    assert status == 204, 'Login failed'
                    cookie = SimpleCookie(headers['Set-Cookie'])
                    token = cookie['watchbrief_session'].value
                    tokens.append(token)
                    return token

                token = login()
                token2 = login()
                other_token = login(1)
                order_one_token = None
                if home:
                    order_one_login = 'verify_e2e_order_one'
                    cli('user-create', order_one_login, passwords[2])
                    order_one_token = login(password=passwords[2], login_id=order_one_login)
                    created = request('/api/collections', order_one_token,
                        {'name': '一件だけの架空Collection', 'research_instruction': '隔離検証用', 'initial_lookback_mode': 'ai', 'initial_lookback_days': None},
                        extra_headers={'Idempotency-Key': '81112233-4455-4677-8899-aabbccddeeff'})
                    assert created[0] == 201
                for path in ('/api/me', '/api/collections', '/api/reports'):
                    assert request(path, token)[0] == 200
                for kind in ('collections', 'reports'):
                    key = 'collection' if kind == 'collections' else 'report'
                    assert request(f'/api/{kind}/' + ids[logins[0]][key], token)[0] == 200
                    other = request(f'/api/{kind}/' + ids[logins[1]][key], token)
                    missing = request(f'/api/{kind}/00000000000000000000000000', token)
                    assert other[0] == missing[0] == 404 and other[2] == missing[2]
                for path, data in (('/api/login', {'login_id': logins[0], 'password': passwords[0]}), ('/api/logout', {})):
                    for invalid_origin in (None, 'null', 'https://external.invalid'):
                        assert request(path, token, data, invalid_origin)[0] == 403
                if queue_claim:
                    script('prepare-queue-verification.py')
                    config_path = stage / '.local/queue-verification.json'
                    def queue_dsn(role, filename):
                        secret = (stage / '.local' / filename).read_text().rstrip('\n')
                        return 'postgresql://' + role + ':' + urllib.parse.quote(secret, safe='') + '@127.0.0.1:' + str(db_port) + '/watchbrief?sslmode=disable&connect_timeout=5'
                    owner = sql("SELECT id FROM app.users WHERE login_id='" + logins[0] + "'")
                    config_path.write_text(json.dumps(dict(admin_dsn=queue_dsn('postgres', 'postgres-admin-password'), worker_dsn=queue_dsn('watchbrief_worker', 'watchbrief-worker-password'), scheduler_dsn=queue_dsn('watchbrief_scheduler', 'watchbrief-scheduler-password'), owner_id=owner, project=project)))
                    config_path.chmod(0o600)
                    checked = subprocess.run(['go', 'test', '-race', '-tags', 'queueintegration', './internal/adapter/postgres', '-run', '^TestGenerationQueue$', '-count=1', '-v'], cwd=ROOT / 'backend', env={**environment, 'WATCHBRIEF_QUEUE_TEST_CONFIG': str(config_path)}, capture_output=True, text=True, timeout=120)
                    labels = {'connections','empty','same_id','distinct','terminal','rollback','ack','advisory','row_lock','future','permissions','history','complete'}
                    stages = [line.removeprefix('queue_stage=') for line in (checked.stdout + '\n' + checked.stderr).splitlines() if line.startswith('queue_stage=') and line.removeprefix('queue_stage=') in labels]
                    if checked.returncode or '--- PASS: TestGenerationQueue' not in checked.stdout or 'complete' not in stages:
                        raise AssertionError('Dedicated queue test failed at ' + (stages[-1] if stages else 'build_or_start') + '; private output suppressed')
                    if enqueue:
                        saved = subprocess.run(['go', 'test', '-race', '-tags', 'queueintegration', './internal/adapter/postgres', '-run', '^TestGenerationEnqueue$', '-count=1', '-v'], cwd=ROOT / 'backend', env={**environment, 'WATCHBRIEF_QUEUE_TEST_CONFIG': str(config_path)}, capture_output=True, text=True, timeout=120)
                        labels = {'connections','saved','schedule_match','completion_saved','completion_ready','completion_attempt_lock_denied','completion_job_lock_denied','completion_preflight_lock_error','completion_preflight_lock_42501','completion_preflight_lock_42601','completion_preflight_lock_0A000','completion_preflight_lock_42703','completion_preflight_lock_42P01','completion_preflight_lock_22023','completion_preflight_state_error','completion_preflight_report_error','completion_preflight_ok','completion_first_saved','completion_hierarchy','completion_read','completion_replay','completion_failure_claimed','completion_failed','completion_error_running','completion_error_failed','completion_error_other','same_slot','eligibility','rollback','ack','update_first','enqueue_first','delete_first','permissions','complete'}
                        steps = [line for line in saved.stdout.splitlines() if line.startswith('enqueue_stage=') and line.split('=',1)[1] in labels]
                        if saved.returncode or '--- PASS: TestGenerationEnqueue' not in saved.stdout or 'enqueue_stage=complete' not in steps:
                            raise AssertionError('Dedicated enqueue test failed at ' + (steps[-1] if steps else 'build_or_start') + '; private output suppressed')
                        heartbeat = subprocess.run(['go', 'test', '-race', '-tags', 'queueintegration', './internal/adapter/postgres', '-run', '^TestGenerationHeartbeat$', '-count=1', '-v'], cwd=ROOT / 'backend', env={**environment, 'WATCHBRIEF_QUEUE_TEST_CONFIG': str(config_path)}, capture_output=True, text=True, timeout=120)
                        heartbeat_labels = {'connections','collection','target','schedule','enqueued','claimed','claim_error','claim_empty','claim_mismatch','first_saved','replay_monotonic','ack_recovered','prestart_rejected','permissions','terminal_rejected','unchanged','complete'}
                        heartbeat_steps = [line.removeprefix('heartbeat_stage=') for line in (heartbeat.stdout + '\n' + heartbeat.stderr).splitlines() if line.startswith('heartbeat_stage=') and line.removeprefix('heartbeat_stage=') in heartbeat_labels]
                        if heartbeat.returncode or '--- PASS: TestGenerationHeartbeat' not in heartbeat.stdout or 'complete' not in heartbeat_steps:
                            raise AssertionError('Dedicated heartbeat test failed at ' + (heartbeat_steps[-1] if heartbeat_steps else 'build_or_start') + '; private output suppressed')
                        failed = subprocess.run(['go', 'test', '-race', '-tags', 'queueintegration', './internal/adapter/postgres', '-run', '^TestGenerationFailure$', '-count=1', '-v'], cwd=ROOT / 'backend', env={**environment, 'WATCHBRIEF_QUEUE_TEST_CONFIG': str(config_path)}, capture_output=True, text=True, timeout=120)
                        failure_labels = {'connections','collection','target','schedule','enqueued','claimed','claim_error','claim_empty','claim_mismatch','guards','replay','rollback','ack','parallel','heartbeat_race','completion_race','complete'}
                        failure_steps = [line.removeprefix('failure_stage=') for line in (failed.stdout + '\n' + failed.stderr).splitlines() if line.startswith('failure_stage=') and line.removeprefix('failure_stage=') in failure_labels]
                        if failed.returncode or '--- PASS: TestGenerationFailure' not in failed.stdout or 'complete' not in failure_steps:
                            raise AssertionError('Dedicated failure test failed at ' + (failure_steps[-1] if failure_steps else 'build_or_start') + '; private output suppressed')
                        print('Worker known failure: atomic 3 classifications, replay/parallel, rollback/ack recovery, heartbeat/completion races and immutable settings/history: passed', flush=True)
                        print('Scheduler real connection: atomic snapshot/Job, parallel idempotency, stale/off/deleted guards, edit/delete ordering, rollback/ack recovery, least privilege and immutable history: passed', flush=True)
                        print('Worker real connection: monotonic heartbeat, same/older retry, commit-ack recovery, pre-start/terminal rejection, least privilege and unchanged history/settings: passed', flush=True)
                    expected = json.loads(sql("SELECT json_agg(json_build_object('id',id,'status',status))::text FROM app.generation_jobs WHERE id BETWEEN '00000000000000000000124000' AND '00000000000000000000124999'"))
                    visible = {row['id']: row for row in json.loads(request('/api/generation-jobs', token)[2])['generation_jobs']}
                    assert expected and all(row['id'] in visible and visible[row['id']]['status'] == row['status'] for row in expected)
                    foreign = json.loads(request('/api/generation-jobs', other_token)[2])['generation_jobs']
                    assert not any(row['id'] in {item['id'] for item in expected} for row in foreign)
                    queue_history = {table: sql("SELECT coalesce(json_agg(t ORDER BY id)::text,'[]') FROM app." + table + ' t') for table in ('generation_jobs', 'generation_attempts', 'reports')}
                    print('Queue real Worker connection/race: same-ID recovery, Collection serialization/independence, FIFO/locks, OFF/future, rollback/commit-ack recovery, least privilege/history and API owner/status: passed', flush=True)
                if creation:
                    runpy.run_path(str(stage / 'scripts/verify-collection-creation.py'))['verify'](request, sql, token, other_token)
                if updating:
                    runpy.run_path(str(stage / 'scripts/verify-collection-update.py'))['verify'](request, sql, token, other_token, ids[logins[0]]['collection'])
                target_order_checks = None
                if target_order:
                    target_order_checks = runpy.run_path(str(stage / 'scripts/verify-watch-target-order.py'))['verify'](request, sql, token, other_token, logins[0], include_toggle=target_toggle)
                    target_collection = target_order_checks['collection_id']
                    target_snapshot = sql("SELECT coalesce(json_agg(to_jsonb(t) ORDER BY t.id)::text,'[]') FROM app.watch_targets t WHERE collection_id='" + target_collection + "'")
                    runpy.run_path(str(stage / 'scripts/verify-collection-order-replay.py'))['verify'](request, sql, token, logins[0])
                    assert sql("SELECT coalesce(json_agg(to_jsonb(t) ORDER BY t.id)::text,'[]') FROM app.watch_targets t WHERE collection_id='" + target_collection + "'") == target_snapshot
                    print('Existing Collection order request replay left WatchTarget order unchanged: passed', flush=True)
                if targets:
                    runpy.run_path(str(stage / 'scripts/verify-collection-targets.py'))['verify'](request, sql, token, other_token, ids[logins[0]]['collection'])
                if sources:
                    runpy.run_path(str(stage / 'scripts/verify-collection-sources.py'))['verify'](request, sql, token, other_token, ids[logins[0]]['collection'])
                source_delete_checks = None
                if source_delete:
                    source_delete_checks = runpy.run_path(str(stage / 'scripts/verify-collection-source-delete.py'))['verify'](request, sql, token, other_token, logins[0])
                    source_delete_history = {table: sql("SELECT coalesce(json_agg(t ORDER BY id)::text,'[]') FROM app." + table + ' t') for table in ('generation_jobs', 'generation_attempts', 'reports', 'report_target_results', 'report_facts', 'report_sources', 'fact_sources', 'report_source_failures')}
                if schedules:
                    runpy.run_path(str(stage / 'scripts/verify-collection-schedules.py'))['verify'](request, sql, token, other_token, ids[logins[0]]['collection'])
                schedule_delete_checks = None
                if schedule_delete:
                    schedule_delete_checks = runpy.run_path(str(stage / 'scripts/verify-schedule-delete.py'))['verify'](request, sql, token, other_token, logins[0])
                    schedule_delete_history = {table: sql("SELECT coalesce(json_agg(t ORDER BY id)::text,'[]') FROM app." + table + ' t') for table in ('generation_jobs', 'generation_attempts', 'reports', 'report_target_results', 'report_facts', 'report_sources', 'fact_sources', 'report_source_failures')}
                target_delete_checks = None
                if target_delete:
                    target_delete_checks = runpy.run_path(str(stage / 'scripts/verify-watch-target-delete.py'))['verify'](request, sql, token, other_token, logins[0])
                    target_delete_history = {table: sql("SELECT coalesce(json_agg(t ORDER BY id)::text,'[]') FROM app." + table + ' t') for table in ('generation_jobs', 'generation_attempts', 'reports', 'report_target_results', 'report_facts', 'report_sources', 'fact_sources', 'report_source_failures')}
                    # Both suites add distinct history fixtures before browser checks.
                    source_delete_history = target_delete_history
                collection_delete_checks = None
                if collection_delete:
                    collection_delete_checks = runpy.run_path(str(stage / 'scripts/verify-collection-delete.py'))['verify'](request, sql, token, other_token, logins[0])
                    collection_delete_history = {table: sql("SELECT coalesce(json_agg(t ORDER BY id)::text,'[]') FROM app." + table + ' t') for table in ('generation_jobs', 'generation_attempts', 'reports', 'report_target_results', 'report_facts', 'report_sources', 'fact_sources', 'report_source_failures')}
                collection_state_checks = None
                if collection_state:
                    collection_state_checks = runpy.run_path(str(stage / 'scripts/verify-collection-state.py'))['verify'](request, sql, token, other_token, logins[0])
                    collection_state_history = {table: sql("SELECT coalesce(json_agg(t ORDER BY id)::text,'[]') FROM app." + table + ' t') for table in ('generation_jobs', 'generation_attempts', 'reports', 'report_target_results', 'report_facts', 'report_sources', 'fact_sources', 'report_source_failures')}
                if markdown:
                    for index, login_id in enumerate(logins):
                        mid = ids[login_id]['markdown_report']
                        status,_,body = request('/api/reports/'+mid, token if index==0 else other_token)
                        assert status==200
                        assert json.loads(body)['body_markdown']==json.loads(sql("SELECT to_json(body_markdown)::text FROM app.reports WHERE id='"+mid+"'"))
                    other = request('/api/reports/'+ids[logins[1]]['markdown_report'],token)
                    missing = request('/api/reports/00000000000000000000000000',token)
                    assert other[0]==missing[0]==404 and other[2]==missing[2]
                if daily:
                    daily_checks = runpy.run_path(str(stage / 'scripts/verify-daily-jobs.py'))['verify'](request,sql,token,other_token)
                    tokens.extend(daily_checks['tokens'])
                    daily_history = {table: sql("SELECT coalesce(json_agg(t ORDER BY id)::text,'[]') FROM app."+table+' t') for table in ('generation_jobs','generation_attempts','reports','report_target_results','report_facts','report_sources','fact_sources','report_source_failures')}
                collection_history = None
                collection_checks = None
                if collection_jobs:
                    collection_checks = runpy.run_path(str(stage / 'scripts/verify-collection-generation-jobs.py'))['verify'](request,sql,token,other_token)
                    tokens.extend(collection_checks['tokens'])
                    collection_history = {table: sql("SELECT coalesce(json_agg(t ORDER BY id)::text,'[]') FROM app."+table+' t') for table in ('generation_jobs','generation_attempts','reports','report_target_results','report_facts','report_sources','fact_sources','report_source_failures')}
                if pages:
                    page_checks = runpy.run_path(str(stage / 'scripts/verify-report-pages.py'))['verify'](request,sql,token,other_token)
                    tokens.extend(page_checks['tokens'])
                    page_history = {table: sql("SELECT coalesce(json_agg(t ORDER BY id)::text,'[]') FROM app."+table+' t') for table in ('generation_jobs','generation_attempts','reports','report_target_results','report_facts','report_sources','fact_sources','report_source_failures')}
                home_checks = None
                home_history = None
                if home:
                    home_checks = runpy.run_path(str(stage / 'scripts/verify-home.py'))['verify'](request,sql,token,other_token,order_one_token,logins[0])
                    home_history = {table: sql("SELECT coalesce(json_agg(t ORDER BY id)::text,'[]') FROM app."+table+' t') for table in ('generation_jobs','generation_attempts','reports','report_target_results','report_facts','report_sources','fact_sources','report_source_failures')}
                before = sql("SELECT json_agg(u ORDER BY id)::text FROM app.users u")
                sessions = sql("SELECT json_agg(s ORDER BY id)::text FROM app.auth_sessions s")
                compose('stop', 'postgres')
                for path, data in (('/api/login', {'login_id': logins[0], 'password': passwords[0]}),
                                   ('/api/me', None), ('/api/collections', None), ('/api/reports', None), ('/api/generation-jobs', None), ('/api/home', None),
                                   ('/api/collections/' + ids[logins[0]]['collection'], None),
                                   ('/api/reports/' + ids[logins[0]]['report'], None), ('/api/logout', {})):
                    status, headers, body = request(path, token, data)
                    assert status == 500 and json.loads(body)['error']['code'] == 'internal_error'
                    assert headers.get('Set-Cookie') is None, 'Failure altered Cookie'
                if collection_jobs:
                    status, headers, body = request('/api/collections/'+collection_checks['identifiers'][-1]+'/generation-jobs', token)
                    assert status == 500 and json.loads(body)['error']['code'] == 'internal_error'
                    assert headers.get('Set-Cookie') is None
                cli('password-reset', logins[0], passwords[2], success=False)
                compose('up', '-d', '--wait', 'postgres')
                assert sql('SELECT json_agg(u ORDER BY id)::text FROM app.users u') == before
                assert sql('SELECT json_agg(s ORDER BY id)::text FROM app.auth_sessions s') == sessions
                for path in ('/api/me', '/api/collections', '/api/reports'):
                    assert request(path, token)[0] == 200
                fresh = login()
                assert request('/api/logout', fresh, {})[0] == 204
                assert request('/api/me', fresh)[0] == 401
                cli('password-reset', logins[0], passwords[2])
                for old in (token, token2):
                    assert request('/api/me', old)[0] == 401
                    if updating:
                        assert request('/api/collections/' + ids[logins[0]]['collection'], old,
                                       dict(name='架空', research_instruction='', initial_lookback_mode='ai', initial_lookback_days=None, version='1'),
                                       method='PATCH', extra_headers={'Idempotency-Key': '00112233-4455-4677-8899-aabbccddeeff'})[0] == 401
                assert request('/api/me', other_token)[0] == 200
                assert request('/api/login', data={'login_id': logins[0], 'password': passwords[0]})[0] == 401
                token = login(password=passwords[2])
                assert request('/api/logout', token, {})[0] == 204
                assert request('/api/me', token)[0] == 401
                print('API happy path, CSRF/owner isolation, actual DB outage/recovery, reset atomicity and all old tokens rejected: passed', flush=True)
                # Browser receives private generated fixtures through a mode-600 file.
                fixture = stage / '.local/browser.json'
                fixture.write_text(json.dumps(dict(login_id=logins[0], password=passwords[2], ids=ids[logins[0]],
                                                   origin=origin, project=project, api_port=api_port, verify_creation=creation, verify_update=updating, verify_targets=targets, verify_target_order=target_order, verify_target_toggle=target_toggle, verify_sources=sources, verify_source_delete=source_delete, source_delete=source_delete_checks, verify_schedules=schedules, verify_collection_delete=collection_delete, collection_delete=collection_delete_checks, verify_collection_state=collection_state, collection_state=collection_state_checks, verify_target_delete=target_delete, target_delete=target_delete_checks, verify_schedule_delete=schedule_delete, schedule_delete=schedule_delete_checks, verify_markdown=markdown, verify_pages=pages, verify_daily=daily, verify_collection_jobs=collection_jobs, verify_home=home, home=home_checks)))
                print(run([node_binary, str(ROOT / 'scripts/verify-issue17-browser.mjs'), str(fixture)], timeout=420 if updating else 300), end='', flush=True)
                tokens.extend(json.loads(fixture.read_text())['browser_tokens'])
                if queue_claim:
                    assert all(sql("SELECT coalesce(json_agg(t ORDER BY id)::text,'[]') FROM app." + table + ' t') == value for table, value in queue_history.items())
                    print('Queue verification/browser preserved final Job/Attempt/Report history: passed', flush=True)
                if collection_delete:
                    assert all(sql("SELECT coalesce(json_agg(t ORDER BY id)::text,'[]') FROM app." + table + ' t') == value for table, value in collection_delete_history.items())
                if collection_state:
                    assert all(sql("SELECT coalesce(json_agg(t ORDER BY id)::text,'[]') FROM app." + table + ' t') == value for table, value in collection_state_history.items())
                    print('Collection state browser created no generation history and preserved all saved history: passed', flush=True)
                if target_delete:
                    assert all(sql("SELECT coalesce(json_agg(t ORDER BY id)::text,'[]') FROM app." + table + ' t') == value for table, value in target_delete_history.items())
                    print('Target deletion browser preserved complete generation/Report history: passed', flush=True)
                if schedule_delete:
                    assert all(sql("SELECT coalesce(json_agg(t ORDER BY id)::text,'[]') FROM app." + table + ' t') == value for table, value in schedule_delete_history.items())
                    print('Schedule deletion browser preserved complete generation/Report history: passed', flush=True)
                if source_delete:
                    assert all(sql("SELECT coalesce(json_agg(t ORDER BY id)::text,'[]') FROM app." + table + ' t') == value for table, value in source_delete_history.items())
                    print('Source deletion browser preserved complete generation and Report history: passed', flush=True)
                if daily:
                    assert all(sql("SELECT coalesce(json_agg(t ORDER BY id)::text,'[]') FROM app."+table+' t') == value for table,value in daily_history.items())
                    print('Daily Jobs viewing preserved complete saved history: passed',flush=True)
                if collection_jobs:
                    assert all(sql("SELECT coalesce(json_agg(t ORDER BY id)::text,'[]') FROM app."+table+' t') == value for table,value in collection_history.items())
                    print('Collection Jobs viewing preserved complete saved history: passed',flush=True)
                if pages:
                    assert all(sql("SELECT coalesce(json_agg(t ORDER BY id)::text,'[]') FROM app."+table+' t') == value for table,value in page_history.items())
                    print('Report pages viewing preserved complete saved history: passed',flush=True)
                if home:
                    assert all(sql("SELECT coalesce(json_agg(t ORDER BY id)::text,'[]') FROM app."+table+' t') == value for table,value in home_history.items())
                    print('Home viewing preserved complete saved history: passed',flush=True)
                    home_token = login(password=passwords[2])
                    runpy.run_path(str(stage / 'scripts/verify-home.py'))['verify_deleted_and_empty'](request,sql,home_token,other_token,logins[1],ids[logins[1]]['report'],home_checks)
                    assert request('/api/logout', home_token, {})[0] == 204
                    replay_token = login(password=passwords[2])
                    runpy.run_path(str(stage / 'scripts/verify-collection-order-replay.py'))['verify'](request, sql, replay_token, logins[0])
                    assert request('/api/logout', replay_token, {})[0] == 204
                    replay_token = login(password=passwords[2])
                    runpy.run_path(str(stage / 'scripts/verify-collection-creation.py'))['verify'](request, sql, replay_token, other_token)
                    runpy.run_path(str(stage / 'scripts/verify-collection-update.py'))['verify'](request, sql, replay_token, other_token, ids[logins[0]]['collection'])
                    assert request('/api/logout', replay_token, {})[0] == 204
                    print('Legacy Collection creation/update request replay after reorder: passed', flush=True)
                if markdown:
                    assert all(sql("SELECT coalesce(json_agg(t ORDER BY id)::text,'[]') FROM app."+table+' t') == value for table,value in markdown_history.items())
                    print('Markdown viewing preserved all saved history and body/API values; old seed history unchanged: passed', flush=True)
                output.flush()
                log_text = logs.read_text()
                for line in log_text.splitlines():
                    entry = json.loads(line)
                    if entry.get('level') == 'ERROR':
                        assert all(entry.get(key) for key in ('time', 'msg', 'operation', 'stage', 'result', 'version'))
                operations = {json.loads(line).get('operation') for line in log_text.splitlines() if json.loads(line).get('level') == 'ERROR'}
                assert {'login', 'current_user', 'collection_read', 'report_read', 'logout'} <= operations
                if collection_jobs:
                    assert 'collection_generation_jobs_read' in operations
                if home:
                    assert 'home_read' in operations
                hashes = sql("SELECT string_agg(password_hash,chr(10)) FROM app.users").splitlines()
                hashes += [row['password_hash'] for row in json.loads(before)]
                token_hashes = sql("SELECT string_agg(encode(token_hash,'hex'),chr(10)) FROM app.auth_sessions").splitlines()
                token_hashes += [hashlib.sha256(base64.urlsafe_b64decode(token + '=')).hexdigest() for token in tokens]
                content = json.loads(sql("SELECT json_build_array((SELECT json_agg(research_instruction) FROM app.collections),(SELECT json_agg(body_markdown) FROM app.reports),(SELECT json_agg(name) FROM app.watch_targets),(SELECT json_agg(instruction) FROM app.watch_targets),(SELECT json_agg(name) FROM app.information_sources),(SELECT json_agg(url) FROM app.information_sources),(SELECT json_agg(instruction) FROM app.information_sources),(SELECT json_agg(cron_expression) FROM app.collection_schedules))::text"))
                # Empty optional instructions cannot be searched as private content.
                private_content = [value for group in content for value in (group or []) if value]
                forbidden = private_content + passwords + tokens + hashes + token_hashes + [auth_marker, '127.0.0.1', 'postgresql://', 'postgres://', '$argon2id$', 'Authorization', 'Cookie', 'watchbrief_session', '架空コレクション', '外部取得を行わない検証用。', '# 架空の保存済みReport']
                forbidden += [p.read_text().strip() for p in (stage / '.local').glob('*-password')]
                if daily:
                    forbidden += json.loads(sql("SELECT json_agg(collection_name)::text FROM app.generation_jobs"))
                    forbidden += json.loads(sql("SELECT json_agg(input_snapshot::text)::text FROM app.generation_jobs"))
                    forbidden += [value for value in daily_checks['cursors'] if value]
                if collection_jobs:
                    forbidden += [value for value in collection_checks['cursors'] if value]
                    forbidden += [value for value in collection_checks['identifiers'] if value]
                    forbidden += json.loads(sql("SELECT coalesce(json_agg(collection_name)::text,'[]') FROM app.generation_jobs"))
                    forbidden += json.loads(sql("SELECT coalesce(json_agg(input_snapshot::text)::text,'[]') FROM app.generation_jobs"))
                if pages:
                    forbidden += [value for value in page_checks['cursors'] if value]
                if home:
                    for key, value in home_checks.items():
                        if key == 'as_of_date':
                            continue
                        forbidden.extend(value if isinstance(value, list) else [value])
                    forbidden += ['現在のCollection名（架空）', '成功時の履歴名（架空）', '空の架空Collection']
                for value in forbidden:
                    assert value and value not in log_text, 'Private log content'
                for body in responses:
                    assert all(value not in body for value in forbidden), 'Private API error content'
                print('Structured failure labels and API/CLI/log secret/content exclusion: passed', flush=True)
        finally:
            try:
                if process is not None and process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
            finally:
                # Project name is generated here; only this run's volume is removed.
                compose('down', '--volumes', '--remove-orphans')
                assert normal_db_state() == normal_before, 'Normal DB lifecycle changed during verification'
    print('Issue #17 isolated verification passed; disposable project and private state removed.')


if __name__ == '__main__':
    main()
