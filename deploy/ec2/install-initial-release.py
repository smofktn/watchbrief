"""Install the fixed initial EC2 release from a checksum-verified archive on stdin."""
import hashlib
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
import tarfile
import tempfile


COMMIT = '9e90644ea38f155c77f009b1185cc75642381727'
BASE = Path('/opt/watchbrief')


def install(archive, expected):
    if hashlib.file_digest(archive, 'sha256').hexdigest() != expected:
        raise ValueError('archive checksum mismatch')
    archive.seek(0)
    releases = BASE / 'releases'
    for directory in (BASE, releases):
        directory.mkdir(mode=0o755, exist_ok=True)
        info = directory.lstat()
        if directory.is_symlink() or not directory.is_dir() or info.st_uid != 0 or info.st_mode & 0o022:
            raise ValueError('unsafe release directory')
    current = BASE / 'current'
    target = releases / COMMIT
    if current.exists() or current.is_symlink() or target.exists() or target.is_symlink():
        raise ValueError('initial installation requires an unused release and current path')
    with tempfile.TemporaryDirectory(dir=releases) as scratch:
        unpacked = Path(scratch) / 'release'
        unpacked.mkdir(mode=0o755)
        with tarfile.open(fileobj=archive, mode='r:gz') as bundle:
            seen = set()
            for member in bundle.getmembers():
                path = PurePosixPath(member.name)
                if (path.is_absolute() or '..' in path.parts or path in seen
                        or not path.parts or path.parts[0] not in {'COMMIT', 'SHA256SUMS', 'bin', 'web'}
                        or not (member.isfile() or member.isdir())):
                    raise ValueError('unexpected archive member')
                seen.add(path)
                bundle.extract(member, unpacked, filter='data')
        if (unpacked / 'COMMIT').read_text().strip() != COMMIT:
            raise ValueError('unexpected application commit')
        required = {'COMMIT', 'bin/api', 'bin/user-create', 'bin/password-reset', 'web/index.html'}
        files = {p.relative_to(unpacked).as_posix() for p in unpacked.rglob('*') if p.is_file()}
        manifest = {}
        for line in (unpacked / 'SHA256SUMS').read_text().splitlines():
            match = re.fullmatch(r'([a-f0-9]{64})  ([a-zA-Z0-9_./-]+)', line)
            if not match or match[2] in manifest:
                raise ValueError('invalid release manifest')
            manifest[match[2]] = match[1]
        if files != manifest.keys() | {'SHA256SUMS'} or not required <= manifest.keys():
            raise ValueError('release manifest does not match extracted files')
        for name, digest in manifest.items():
            with (unpacked / name).open('rb') as source:
                if hashlib.file_digest(source, 'sha256').hexdigest() != digest:
                    raise ValueError('release file checksum mismatch')
        for path in unpacked.rglob('*'):
            path.chmod(0o755 if path.is_dir() or path.parent == unpacked / 'bin' else 0o644)
        unpacked.rename(target)
        current.symlink_to(Path('releases') / COMMIT)
    print(f'Installed release {COMMIT}')


if __name__ == '__main__':
    if len(sys.argv) != 2 or not re.fullmatch('[a-f0-9]{64}', sys.argv[1]):
        sys.exit('An expected archive SHA-256 is required.')
    try:
        with tempfile.TemporaryFile() as source:
            shutil.copyfileobj(sys.stdin.buffer, source)
            source.seek(0)
            install(source, sys.argv[1])
    except (OSError, ValueError, tarfile.TarError) as error:
        sys.exit(f'Release installation stopped: {error}')
