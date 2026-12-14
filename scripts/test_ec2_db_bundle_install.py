#!/usr/bin/env python3
"""Install only fake SQL into a temporary directory; never touch EC2 or a DB."""
import importlib.util
import io
import hashlib
import json
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location('installer', Path(__file__).with_name('install-ec2-db-bundle.py'))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def bundle(files, manifest=None):
    details = {'format': 1, 'app_commit': module.COMMIT,
               'last_migration': 25, 'goose_version': 'v3.29.0',
               'files': {name: hashlib.sha256(value).hexdigest()
                         for name, value in files.items()}}
    if manifest is not None:
        details.update(manifest)
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode='w:gz') as archive:
        entries = dict(files)
        entries['manifest.json'] = json.dumps(details).encode()
        for name, content in entries.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            info.mode = 0o644
            archive.addfile(info, io.BytesIO(content))
    return output.getvalue()


class BundleInstallTests(unittest.TestCase):
    def files(self):
        result = {
            'backend/db/bootstrap-local-roles.sql': b'-- CREATE ROLE watchbrief_api;\n',
            'backend/db/provision-generation-worker.sql': b'CREATE ROLE watchbrief_worker NOLOGIN;\n',
            'backend/db/provision-generation-scheduler.sql': b'CREATE ROLE watchbrief_scheduler NOLOGIN;\n',
        }
        for number in range(1, 26):
            result[f'backend/db/goose/{number:06}_test.sql'] = b'-- fictional migration\n'
        return result

    def write_bundle(self, root, content):
        path = root / 'bundle.tar.gz'
        path.write_bytes(content)
        return path

    def test_installs_only_expected_files_and_preserves_identical_rerun(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = self.write_bundle(root, bundle(self.files()))
            destination = root / 'opt/db' / module.COMMIT
            self.assertEqual(module.install(path, destination, owner=__import__('os').geteuid()), 29)
            self.assertTrue((destination / 'manifest.json').is_file())
            role_spec = importlib.util.spec_from_file_location(
                'role_loader', Path(__file__).with_name('ec2-db-provision-roles.py'))
            role_loader = importlib.util.module_from_spec(role_spec)
            role_spec.loader.exec_module(role_loader)
            loaded = role_loader.load_bootstrap_sql(destination, owner=os.geteuid())
            self.assertIn('watchbrief_worker', loaded)
            before = {p.relative_to(destination).as_posix(): (p.read_bytes(), p.stat().st_ino)
                      for p in destination.rglob('*') if p.is_file()}
            self.assertEqual(module.install(path, destination, owner=__import__('os').geteuid()), 29)
            after = {p.relative_to(destination).as_posix(): (p.read_bytes(), p.stat().st_ino)
                     for p in destination.rglob('*') if p.is_file()}
            self.assertEqual(before, after)

    def test_rejects_hash_version_path_link_and_incomplete_sequence(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            good = self.files()
            cases = []
            cases.append(bundle(good, {'app_commit': '0' * 40}))
            first = next(iter(good))
            original_hashes = {name: hashlib.sha256(value).hexdigest()
                               for name, value in good.items()}
            cases.append(bundle(good | {first: b'-- altered\n'}, {'files': original_hashes}))
            cases.append(bundle(good | {'../outside': b'private'}))
            cases.append(bundle({k: v for k, v in good.items() if '/000025_' not in k}))
            for index, content in enumerate(cases):
                with self.subTest(index=index):
                    path = self.write_bundle(root, content)
                    with self.assertRaises((ValueError, json.JSONDecodeError)):
                        module.validate_bundle(path)

    def test_conflicting_existing_file_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = self.write_bundle(root, bundle(self.files()))
            destination = root / 'opt/db' / module.COMMIT
            module.install(path, destination, owner=__import__('os').geteuid())
            target = destination / 'backend/db/bootstrap-local-roles.sql'
            target.write_bytes(b'local change')
            with self.assertRaisesRegex(ValueError, 'Existing SQL differs'):
                module.install(path, destination, owner=__import__('os').geteuid())
            self.assertEqual(target.read_bytes(), b'local change')


if __name__ == '__main__':
    unittest.main()
