#!/usr/bin/env python3
"""Stage public preparation code only; never installs it or creates a secret."""
import hashlib
import os
from pathlib import Path
import re
import shlex
import subprocess

COMMIT = '9e90644ea38f155c77f009b1185cc75642381727'
GOOSE_SHA256 = 'cc56e2f75532a4dd52f5ef2d31db0121e91079a9c2617bc0ad4e04e2d41c228b'


def run(argv):
    result = subprocess.run(argv, capture_output=True, text=True, timeout=45)
    if result.returncode:
        raise SystemExit('Public code staging failed; no installation or DB operation requested.')
    return result.stdout.strip()


def main():
    host = os.environ.get('SSH_HOST', 'watchbrief')
    if re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}', host) is None:
        raise SystemExit('SSH_HOST must be an existing SSH alias, without options or an address.')
    options = ['-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
               '-o', 'ConnectTimeout=10']
    directory = Path(__file__).resolve().parent
    target = run(['ssh', *options, host, 'mktemp -d /tmp/watchbrief-db-secrets.XXXXXXXXXX'])
    if re.fullmatch(r'/tmp/watchbrief-db-secrets\.[A-Za-z0-9]{10}', target) is None:
        raise SystemExit('Unexpected staging path; no files transferred.')
    names = ('ec2-db-secrets.py', 'ec2-db-operations.mk',
             'install-ec2-db-bundle.py', 'ec2-db-provision-roles.py',
             'install-ec2-goose.py', 'ec2-db-migrate.py')
    bundle = directory.parent / '.local' / 'ec2-db' / (COMMIT + '.tar.gz')
    goose = directory.parent / '.local' / 'bin' / 'goose'
    if hashlib.sha256(goose.read_bytes()).hexdigest() != GOOSE_SHA256:
        raise SystemExit('Pinned Goose binary checksum mismatch; nothing transferred.')
    for source in [*(directory / name for name in names), bundle, goose]:
        name = source.name
        expected = hashlib.sha256(source.read_bytes()).hexdigest()
        run(['scp', *options, str(source), host + ':' + target + '/' + name])
        output = run(['ssh', *options, host,
                      'sha256sum -- ' + shlex.quote(target + '/' + name)])
        if not output.split() or output.split()[0] != expected:
            raise SystemExit('Staged code checksum mismatch; do not install it.')
    print('Public code checksum verified. Not installed; no secrets created.')
    print(target)


if __name__ == '__main__':
    try:
        main()
    except (OSError, subprocess.TimeoutExpired):
        raise SystemExit('Public code staging interrupted; no installation or DB operation requested.') from None
