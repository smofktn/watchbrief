"""Send a local release to the existing EC2 host and install it without starting a service."""
import hashlib
from pathlib import Path
import shlex
import subprocess


root = Path(__file__).resolve().parent.parent
commit = '9e90644ea38f155c77f009b1185cc75642381727'
archive = root / '.local/ec2-release' / (commit + '.tar.gz')
installer = (root / 'deploy/ec2/install-initial-release.py').read_text()
with archive.open('rb') as source:
    digest = hashlib.file_digest(source, 'sha256').hexdigest()
    source.seek(0)
    remote = shlex.join(['sudo', '-n', '/usr/bin/python3', '-c', installer, digest])
    subprocess.run(
        ['ssh', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
         '-o', 'ConnectTimeout=10', 'watchbrief', remote],
        stdin=source, check=True,
    )
