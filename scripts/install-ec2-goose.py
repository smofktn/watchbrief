#!/usr/bin/env python3
"""Install the pinned official Goose binary from a verified staged file."""
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile


VERSION = 'v3.29.0'
SHA256 = 'cc56e2f75532a4dd52f5ef2d31db0121e91079a9c2617bc0ad4e04e2d41c228b'
DESTINATION = Path('/usr/local/libexec/watchbrief/goose-' + VERSION)


class Rejected(Exception):
    """Safe error without source paths or tool diagnostics."""


def require(condition, reason):
    if not condition:
        raise Rejected(reason)


def verify_binary(path, run=subprocess.run, expected=SHA256, temporary_root='/run'):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as error:
        raise Rejected('goose_file_open') from error
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_size <= 60_000_000,
                'goose_file_type')
        chunks = []
        remaining = info.st_size
        while remaining:
            chunk = os.read(fd, min(remaining, 1024 * 1024))
            require(bool(chunk), 'goose_file_changed')
            chunks.append(chunk)
            remaining -= len(chunk)
        content = b''.join(chunks)
        require(len(content) == info.st_size, 'goose_file_changed')
    finally:
        os.close(fd)
    require(hashlib.sha256(content).hexdigest() == expected, 'goose_checksum')
    with tempfile.TemporaryDirectory(prefix='watchbrief-goose-', dir=temporary_root) as directory:
        os.chmod(directory, 0o700)
        temporary = Path(directory) / 'goose'
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o700)
        with os.fdopen(fd, 'wb') as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        version = run([str(temporary), '-version'], capture_output=True,
                      text=True, timeout=15, env={'PATH': '/usr/bin:/bin', 'LANG': 'C'})
    require(version.returncode == 0
            and (version.stdout + version.stderr).strip() == 'goose version: ' + VERSION,
            'goose_version')
    return content


def install(source, destination=DESTINATION, owner=0, run=subprocess.run,
            expected=SHA256, temporary_root='/run'):
    require(os.geteuid() == owner, 'root_required')
    content = verify_binary(source, run=run, expected=expected,
                            temporary_root=temporary_root)
    directory = destination.parent
    info = directory.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == owner
            and stat.S_IMODE(info.st_mode) == 0o755, 'install_directory')
    if destination.exists() or destination.is_symlink():
        info = destination.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_uid == owner
                and stat.S_IMODE(info.st_mode) == 0o755
                and destination.read_bytes() == content, 'existing_goose_differs')
        return False
    temporary_name = None
    try:
        with tempfile.NamedTemporaryFile(dir=directory, prefix='.goose-', delete=False) as output:
            temporary_name = output.name
            os.fchmod(output.fileno(), 0o755)
            if os.geteuid() == 0:
                os.fchown(output.fileno(), owner, 0)
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        try:
            os.link(temporary_name, destination, follow_symlinks=False)
        except FileExistsError:
            info = destination.lstat()
            require(stat.S_ISREG(info.st_mode) and info.st_uid == owner
                    and stat.S_IMODE(info.st_mode) == 0o755
                    and destination.read_bytes() == content, 'existing_goose_differs')
            return False
        directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        if temporary_name is not None:
            Path(temporary_name).unlink(missing_ok=True)
    return True


def main():
    require(len(sys.argv) == 2, 'source_required')
    source = Path(sys.argv[1])
    installed = install(source)
    print(json.dumps({'operation': 'db_goose_install', 'result': 'verified',
                      'version': VERSION, 'installed': installed}))


if __name__ == '__main__':
    try:
        main()
    except Rejected as error:
        print(json.dumps({'operation': 'db_goose_install', 'result': 'rejected',
                          'reason': str(error)}))
        sys.exit(1)
    except (OSError, subprocess.TimeoutExpired):
        print(json.dumps({'operation': 'db_goose_install', 'result': 'rejected',
                          'reason': 'operation_failed'}))
        sys.exit(1)
