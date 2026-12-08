#!/usr/bin/env python3
"""Temporary fictional queue LOGINs, only inside the verified disposable project."""
import json
import os
from pathlib import Path
import runpy
import subprocess

ROOT = Path(__file__).resolve().parent.parent

def main():
    project = os.environ.get('COMPOSE_PROJECT_NAME', '')
    if not str(ROOT).startswith('/tmp/watchbrief-issue17-') or not project.startswith('watchbrief-verify-') or os.environ.get('COMPOSE_FILE') != str(ROOT / 'compose.yaml') or os.environ.get('DB_PORT', '5432') == '5432':
        raise SystemExit('Refusing queue verification outside a disposable project.')
    result = subprocess.run(['docker', 'compose', 'ps', '--format', 'json'], cwd=ROOT, capture_output=True, text=True)
    identity = json.loads(result.stdout) if result.returncode == 0 else {}
    if identity.get('Project') != project or identity.get('Service') != 'postgres':
        raise SystemExit('Disposable project identity mismatch.')
    prepare = runpy.run_path(str(ROOT / 'scripts/prepare-postgres.py'))['prepare']
    psql = runpy.run_path(str(ROOT / 'scripts/bootstrap-postgres-roles.py'))['psql']
    for role, filename in [('watchbrief_worker', 'watchbrief-worker-password'), ('watchbrief_scheduler', 'watchbrief-scheduler-password')]:
        secret = ROOT / '.local' / filename
        prepare(secret)
        password = secret.read_text().rstrip('\n')
        if not password or '\n' in password or '\r' in password:
            raise SystemExit('Invalid fictional queue credential.')
        psql(['--single-transaction', '-q', '-c', 'ALTER ROLE ' + role + ' LOGIN', '-c', '\\password ' + role], password + '\n' + password + '\n')
    print('Disposable Scheduler/Worker LOGINs prepared; credential values suppressed.')

if __name__ == '__main__':
    main()
