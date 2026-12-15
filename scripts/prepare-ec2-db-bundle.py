#!/usr/bin/env python3
"""Package public DB SQL from the agreed app commit. No SSH or DB operations."""
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tarfile
import tempfile

APP_COMMIT = '9e90644ea38f155c77f009b1185cc75642381727'
LAST_MIGRATION = 25
BOOTSTRAP = (
    'backend/db/bootstrap-local-roles.sql',
    'backend/db/provision-generation-worker.sql',
    'backend/db/provision-generation-scheduler.sql',
)
SQL_NAME = re.compile(r'backend/db/goose/([0-9]{6})_[a-z0-9_]+\.sql')


def git(root, *arguments):
    result = subprocess.run(['git', '-C', str(root), *arguments],
                            capture_output=True, timeout=30)
    if result.returncode:
        raise ValueError('Pinned app commit could not be read; nothing packaged.')
    return result.stdout


def validate_names(names):
    migrations = [name for name in names if name not in BOOTSTRAP]
    versions = []
    for name in migrations:
        match = SQL_NAME.fullmatch(name)
        if match is None:
            raise ValueError('Unexpected public SQL path; nothing packaged.')
        versions.append(int(match[1]))
    if (len(names) != len(set(names)) or not set(BOOTSTRAP).issubset(names)
            or sorted(versions) != list(range(1, LAST_MIGRATION + 1))):
        raise ValueError('Expected bootstrap SQL and migrations 1-25; nothing packaged.')


def source_files(root):
    if git(root, 'cat-file', '-t', APP_COMMIT).strip() != b'commit':
        raise ValueError('Expected the agreed app commit.')
    names = git(root, 'ls-tree', '-r', '--name-only', APP_COMMIT,
                'backend/db/goose/').decode('ascii').splitlines()
    names += list(BOOTSTRAP)
    validate_names(names)
    return {name: git(root, 'show', APP_COMMIT + ':' + name) for name in sorted(names)}


def archive(files):
    validate_names(list(files))
    manifest = {
        'format': 1, 'app_commit': APP_COMMIT, 'last_migration': LAST_MIGRATION,
        'goose_version': 'v3.29.0',
        'files': {name: hashlib.sha256(content).hexdigest()
                  for name, content in sorted(files.items())},
    }
    entries = dict(files)
    entries['manifest.json'] = (json.dumps(manifest, indent=2, sort_keys=True) + '\n').encode()
    output = io.BytesIO()
    with gzip.GzipFile(fileobj=output, mode='wb', filename='', mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode='w') as bundle:
            for name, content in sorted(entries.items()):
                entry = tarfile.TarInfo(name)
                entry.size = len(content)
                entry.mode = 0o644
                bundle.addfile(entry, io.BytesIO(content))
    return output.getvalue()


def save(root, content):
    directory = root / '.local'
    for path in (directory, directory / 'ec2-db'):
        path.mkdir(mode=0o700, exist_ok=True)
        info = path.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o022):
            raise ValueError('Unsafe local artifact directory; nothing replaced.')
    destination = directory / 'ec2-db' / (APP_COMMIT + '.tar.gz')
    # Publish only a fully written artifact. A previous one must match exactly.
    with tempfile.NamedTemporaryFile(dir=destination.parent, prefix='.bundle-') as temporary:
        temporary.write(content)
        temporary.flush()
        os.fsync(temporary.fileno())
        try:
            os.link(temporary.name, destination)
        except FileExistsError:
            info = destination.lstat()
            if not stat.S_ISREG(info.st_mode) or destination.read_bytes() != content:
                raise ValueError('Existing artifact differs; it was not overwritten.') from None
    return destination


def main():
    root = Path(__file__).resolve().parent.parent
    content = archive(source_files(root))
    path = save(root, content)
    print('Public SQL bundle prepared from the agreed commit; no DB changes or transfer.')
    print(path)
    print('SHA256=' + hashlib.sha256(content).hexdigest())


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise SystemExit('DB bundle preparation failed. Existing artifacts were preserved.') from None
