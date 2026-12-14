#!/usr/bin/env python3
"""Verify and install the fixed public DB SQL bundle without touching a DB."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import tarfile
import tempfile

COMMIT = '9e90644ea38f155c77f009b1185cc75642381727'
DESTINATION = Path('/usr/local/share/watchbrief/db') / COMMIT
BOOTSTRAP = {
    'backend/db/bootstrap-local-roles.sql',
    'backend/db/provision-generation-worker.sql',
    'backend/db/provision-generation-scheduler.sql',
}
MIGRATION = re.compile(r'backend/db/goose/([0-9]{6})_[a-z0-9_]+\.sql')


def validate_bundle(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > 2_000_000:
        raise ValueError('Bundle type or size is invalid.')
    try:
        with tarfile.open(path, 'r:gz') as archive:
            members = archive.getmembers()
            names = [member.name for member in members]
            if len(names) != len(set(names)) or 'manifest.json' not in names:
                raise ValueError('Unexpected bundle contents.')
            files = {}
            for member in members:
                pure = PurePosixPath(member.name)
                if (not member.isfile() or pure.is_absolute()
                        or '..' in pure.parts or member.mode & 0o022):
                    raise ValueError('Unsafe bundle entry.')
                source = archive.extractfile(member)
                if source is None:
                    raise ValueError('Unreadable bundle entry.')
                files[member.name] = source.read(1_000_001)
                if len(files[member.name]) > 1_000_000:
                    raise ValueError('Oversized bundle entry.')
    except (tarfile.TarError, OSError):
        raise ValueError('Bundle could not be read.') from None
    manifest_bytes = files.pop('manifest.json')
    manifest = json.loads(manifest_bytes)
    migration_names = sorted(name for name in files if name.startswith('backend/db/goose/'))
    if set(files) - set(migration_names) != BOOTSTRAP:
        raise ValueError('Unexpected bootstrap SQL contents.')
    if (manifest.get('format') != 1 or manifest.get('app_commit') != COMMIT
            or manifest.get('last_migration') != 25
            or manifest.get('goose_version') != 'v3.29.0'
            or set(manifest.get('files', {})) != set(files)):
        raise ValueError('Bundle manifest does not match the agreed app version.')
    numbers = []
    for name in migration_names:
        match = MIGRATION.fullmatch(name)
        if match is None:
            raise ValueError('Invalid migration name.')
        numbers.append(int(match[1]))
    if numbers != list(range(1, 26)):
        raise ValueError('Migration sequence is incomplete.')
    for name, content in files.items():
        if hashlib.sha256(content).hexdigest() != manifest['files'][name]:
            raise ValueError('Bundle content checksum mismatch.')
    return files | {'manifest.json': manifest_bytes}


def install(source, destination=DESTINATION, owner=0):
    files = validate_bundle(source)
    root = destination.parent.parent
    for directory in (root, destination.parent):
        directory.mkdir(parents=True, exist_ok=True, mode=0o755)
        info = directory.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != owner
                or stat.S_IMODE(info.st_mode) & 0o022):
            raise ValueError('Unsafe DB artifact directory.')
    try:
        destination.mkdir(mode=0o755)
    except FileExistsError:
        pass
    info = destination.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != owner
            or stat.S_IMODE(info.st_mode) & 0o022):
        raise ValueError('Unsafe version directory.')
    for name, content in files.items():
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
        parent_info = target.parent.lstat()
        if (not stat.S_ISDIR(parent_info.st_mode) or parent_info.st_uid != owner
                or stat.S_IMODE(parent_info.st_mode) & 0o022):
            raise ValueError('Unsafe SQL directory.')
        try:
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
        except FileExistsError:
            existing = target.lstat()
            if (not stat.S_ISREG(existing.st_mode) or existing.st_uid != owner
                    or stat.S_IMODE(existing.st_mode) != 0o644
                    or target.read_bytes() != content):
                raise ValueError('Existing SQL differs; nothing was overwritten.') from None
        else:
            with os.fdopen(fd, 'wb') as output:
                os.fchmod(output.fileno(), 0o644)
                output.write(content)
                output.flush()
                os.fsync(output.fileno())
    return len(files)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    args = parser.parse_args()
    if os.geteuid() != 0:
        raise SystemExit('Run with sudo.')
    count = install(args.bundle)
    print(json.dumps({'operation': 'db_bundle_install', 'result': 'verified',
                      'app_commit': COMMIT[:7], 'sql_files': count,
                      'destination': str(DESTINATION)}))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, TypeError, AttributeError, KeyError, json.JSONDecodeError):
        raise SystemExit('DB bundle install rejected; existing files were preserved.') from None
