#!/usr/bin/env python3
"""Stage public guard files over existing SSH; never install, reload or start."""
import hashlib
import os
from pathlib import Path
import re
import subprocess


def main():
    host = os.environ.get('SSH_HOST', 'watchbrief')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', host):
        raise SystemExit('SSH_HOST must be an existing SSH host alias.')
    options = ['-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
               '-o', 'ConnectTimeout=8']
    source = Path(__file__).resolve().parent
    files = [('ec2-db-storage-guard.py', 'verify-db-storage.py'),
             ('ec2-postgresql-storage.conf', '10-watchbrief-storage.conf')]
    phase = 'create_temporary_directory'
    try:
        result = subprocess.run(
            ['ssh', *options, host, 'umask 077; mktemp -d /tmp/watchbrief-db-guard.XXXXXXXXXX'],
            capture_output=True, text=True, check=True, timeout=20,
        )
        remote = result.stdout.strip()
        if not re.fullmatch(r'/tmp/watchbrief-db-guard\.[A-Za-z0-9]{10}', remote):
            raise SystemExit('Unexpected staging path; no files transferred.')
        for filename, destination in files:
            phase = 'transfer_public_file'
            subprocess.run(['scp', *options, str(source / filename),
                            f'{host}:{remote}/{destination}'],
                           capture_output=True, text=True, check=True, timeout=30)
            phase = 'verify_transfer_checksum'
            result = subprocess.run(
                ['ssh', *options, host, f'sha256sum {remote}/{destination}'],
                capture_output=True, text=True, check=True, timeout=20,
            )
            if result.stdout.split()[0] != hashlib.sha256((source / filename).read_bytes()).hexdigest():
                raise SystemExit('Transfer checksum mismatch; do not install staged files.')
        # The default entry point only inspects; it cannot initialize or start DB.
        phase = 'read_only_storage_check'
        result = subprocess.run(
            ['ssh', *options, host, f'sudo -n /usr/bin/python3 {remote}/verify-db-storage.py'],
            capture_output=True, text=True, check=True, timeout=20,
        )
        # Verify a temporary composition, not a live unit or daemon reload.
        phase = 'compose_temporary_unit'
        subprocess.run(
            ['ssh', *options, host,
             f'cat /usr/lib/systemd/system/postgresql@.service '
             f'{remote}/10-watchbrief-storage.conf > {remote}/postgresql@18-main.service'],
            capture_output=True, text=True, check=True, timeout=20,
        )
        phase = 'verify_temporary_unit'
        subprocess.run(
            ['ssh', *options, host, 'sudo -n env SYSTEMD_UNIT_PATH=/run/systemd/generator: '
             'timeout 10s systemd-analyze verify --man=no '
             f'{remote}/postgresql@18-main.service'],
            capture_output=True, text=True, check=True, timeout=20,
        )
    except (OSError, subprocess.SubprocessError, IndexError):
        raise SystemExit(f'Staging/check failed at {phase}; DB and service configuration were not changed. '
                         'A private temporary directory may remain; inspect before retrying.')
    print('Transferred public files and verified SHA-256. Read-only storage check passed.')
    print('Temporary vendor-unit/drop-in composition passed systemd-analyze verify.')
    print(f'EC2 staging directory: {remote}')
    print('Nothing installed, reloaded, enabled or started. Follow the documented steps individually.')


if __name__ == '__main__':
    main()
