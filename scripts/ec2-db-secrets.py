#!/usr/bin/env python3
"""Explicit EC2-only DB secret preparation. Never connects to or changes a DB."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys

PARENT = Path('/etc/watchbrief')
NAMES = (
    'watchbrief-api-password',
    'watchbrief-user-creator-password',
    'watchbrief-password-resetter-password',
    'watchbrief-migrator-password',
)
VALUE = re.compile(rb'[A-Za-z0-9_-]{43}\n')


class Rejected(Exception):
    """A fixed reason only; never external exception text or secret content."""


def require(condition, reason):
    if not condition:
        raise Rejected(reason)


def directory(path, owner):
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == owner
            and stat.S_IMODE(info.st_mode) == 0o700, 'directory_protection')


def read_secret(path, owner):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_uid == owner
                and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1,
                'file_protection')
        value = os.read(fd, 128)
        require(VALUE.fullmatch(value) is not None, 'file_format')
        return value
    finally:
        os.close(fd)


def check(parent=PARENT, owner=0):
    directory(parent, owner)
    target = parent / 'secrets'
    directory(target, owner)
    values = [read_secret(target / name, owner) for name in NAMES]
    require(len(set(values)) == len(NAMES), 'credentials_must_differ')


def prepare(parent=PARENT, owner=0):
    directory(parent, owner)
    lock_fd = os.open(parent / '.db-secrets.lock',
                      os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(lock_fd)
        require(stat.S_ISREG(info.st_mode) and info.st_uid == owner
                and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1,
                'lock_protection')
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Rejected('another_preparation_running') from None
        target = parent / 'secrets'
        already_exists = False
        try:
            target.mkdir(mode=0o700)
        except FileExistsError:
            already_exists = True
        directory(target, owner)
        # Validate every existing file before creating anything. Never replace,
        # chmod, delete or repair an existing credential, including after failure.
        existing = {}
        for name in NAMES:
            path = target / name
            if os.path.lexists(path):
                existing[name] = read_secret(path, owner)
        require(len(set(existing.values())) == len(existing), 'credentials_must_differ')
        # A missing file may be the DB's already assigned credential. Do not
        # replace a lost value, even if all files were lost. Recover manually.
        require(not already_exists or len(existing) == len(NAMES),
                'partial_credentials_manual_recovery')
        used = set(existing.values())
        for name in NAMES:
            if name in existing:
                continue
            while True:
                value = (secrets.token_urlsafe(32) + '\n').encode('ascii')
                if value not in used:
                    break
            fd = os.open(target / name,
                         os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, 'wb') as output:
                output.write(value)
                output.flush()
                os.fsync(output.fileno())
            used.add(value)
        # Persist the newly created names, as well as their contents.
        for path in (target, parent):
            fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        check(parent, owner)
    finally:
        os.close(lock_fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('check', 'prepare'), nargs='?', default='check')
    args = parser.parse_args()
    try:
        require(os.geteuid() == 0, 'root_required')
        (prepare if args.command == 'prepare' else check)()
    except Rejected as error:
        result = {'operation': 'db_secrets_' + args.command,
                  'result': 'rejected', 'reason': str(error)}
    except (OSError, ValueError):
        result = {'operation': 'db_secrets_' + args.command,
                  'result': 'rejected', 'reason': 'file_operation_failed'}
    else:
        result = {'operation': 'db_secrets_' + args.command, 'result': 'verified'}
    print(json.dumps(result))
    return 0 if result['result'] == 'verified' else 1


if __name__ == '__main__':
    sys.exit(main())
