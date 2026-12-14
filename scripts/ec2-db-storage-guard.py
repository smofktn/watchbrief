#!/usr/bin/env python3
"""Read-only ExecStartPre check for the initial EC2 PostgreSQL cluster."""
import json
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import sys

MOUNT = Path('/srv/watchbrief-db')
DATA = MOUNT / 'postgresql/18/main'
UUID_FILE = Path('/etc/watchbrief/db-volume-uuid')
UUID_PATTERN = re.compile(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}')


class Rejected(Exception):
    """A fixed label only: paths, UUIDs and external error text are excluded."""


def reject_unless(condition, label):
    if not condition:
        raise Rejected(label)


def read_private_uuid(path=UUID_FILE, owner=0):
    parent = path.parent
    info = parent.lstat()
    reject_unless(stat.S_ISDIR(info.st_mode) and parent.resolve() == parent,
                  'config_directory_type')
    reject_unless(info.st_uid == owner and stat.S_IMODE(info.st_mode) == 0o700,
                  'config_directory_permissions')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        reject_unless(stat.S_ISREG(info.st_mode), 'config_file_type')
        reject_unless(info.st_uid == owner and stat.S_IMODE(info.st_mode) == 0o600,
                      'config_file_permissions')
        value = os.read(fd, 128).decode('ascii')
    finally:
        os.close(fd)
    reject_unless(UUID_PATTERN.fullmatch(value.rstrip('\n')) is not None
                  and value.count('\n') <= 1, 'config_uuid_format')
    return value.rstrip('\n')


def validate_mount(expected_uuid, payload, target=str(MOUNT)):
    reject_unless(UUID_PATTERN.fullmatch(expected_uuid) is not None, 'config_uuid_format')
    records = payload.get('filesystems') if isinstance(payload, dict) else None
    reject_unless(isinstance(records, list) and len(records) == 1, 'mount_not_unique')
    record = records[0]
    reject_unless(isinstance(record, dict), 'mount_record_invalid')
    reject_unless(record.get('target') == target, 'mount_target_mismatch')
    reject_unless(record.get('uuid') == expected_uuid, 'mount_uuid_mismatch')
    reject_unless(record.get('fstype') == 'ext4', 'mount_filesystem_mismatch')
    reject_unless(record.get('fsroot') == '/', 'mount_subdirectory')
    options = record.get('options')
    reject_unless(isinstance(options, str), 'mount_options_invalid')
    reject_unless('rw' in options.split(',') and 'ro' not in options.split(','),
                  'mount_not_writable')


def validate_data(data=DATA, mount=MOUNT, owner=None):
    if owner is None:
        owner = pwd.getpwnam('postgres').pw_uid
    reject_unless(mount.resolve(strict=True) == mount, 'mount_symlink')
    reject_unless(data.resolve(strict=True) == data and mount in data.parents,
                  'data_directory_location')
    info = data.lstat()
    reject_unless(stat.S_ISDIR(info.st_mode) and info.st_uid == owner
                  and stat.S_IMODE(info.st_mode) == 0o700, 'data_directory_permissions')
    # Reject PG_VERSION symlinks and bound reads even when executed as root.
    fd = os.open(data / 'PG_VERSION', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        reject_unless(stat.S_ISREG(info.st_mode) and info.st_uid == owner,
                      'data_version_file')
        reject_unless(os.read(fd, 32) == b'18\n', 'data_version_mismatch')
    finally:
        os.close(fd)
    # A separately mounted data directory/WAL would escape the verified filesystem.
    device = mount.stat().st_dev
    for name in ['', 'base', 'global', 'pg_wal', 'pg_tblspc']:
        path = data / name
        info = path.lstat()
        reject_unless(stat.S_ISDIR(info.st_mode) and path.resolve(strict=True) == path
                      and info.st_dev == device, 'data_storage_escape')
    reject_unless(not any((data / 'pg_tblspc').iterdir()), 'tablespaces_not_supported')


def check_storage():
    expected = read_private_uuid()
    result = subprocess.run(
        ['/usr/bin/findmnt', '--json', '--mountpoint', str(MOUNT), '--output',
         'TARGET,UUID,FSTYPE,OPTIONS,FSROOT'],
        capture_output=True, text=True, timeout=5, check=False,
        env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LC_ALL': 'C'},
    )
    reject_unless(result.returncode == 0, 'mount_unavailable')
    validate_mount(expected, json.loads(result.stdout))
    validate_data()


def main():
    try:
        reject_unless(len(sys.argv) == 1, 'unexpected_arguments')
        check_storage()
    except Rejected as error:
        print(json.dumps({'operation': 'db_storage_check', 'result': 'rejected',
                          'reason': str(error)}), file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        print(json.dumps({'operation': 'db_storage_check', 'result': 'rejected',
                          'reason': 'inspection_failed'}), file=sys.stderr)
        return 1
    print(json.dumps({'operation': 'db_storage_check', 'result': 'verified'}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
