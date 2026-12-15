#!/usr/bin/env python3
"""No DB/AWS/SSH access; validate frozen artifact boundaries and preservation."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location('bundle', Path(__file__).with_name('prepare-ec2-db-bundle.py'))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class BundleTests(unittest.TestCase):
    def files(self):
        names = [*module.BOOTSTRAP, *[f'backend/db/goose/{n:06}_example.sql' for n in range(1, 26)]]
        return {name: b'-- fictional public SQL\n' for name in names}

    def test_manifest_reproducibility_and_public_entries_only(self):
        files = self.files()
        first = module.archive(files)
        self.assertEqual(first, module.archive(dict(reversed(list(files.items())))))
        with tarfile.open(fileobj=io.BytesIO(first), mode='r:gz') as bundle:
            self.assertEqual(set(bundle.getnames()), set(files) | {'manifest.json'})
            manifest = json.load(bundle.extractfile('manifest.json'))
            self.assertEqual(manifest['app_commit'], module.APP_COMMIT)
            self.assertEqual(manifest['last_migration'], 25)
            for name, content in files.items():
                self.assertEqual(manifest['files'][name], hashlib.sha256(content).hexdigest())
                self.assertTrue(bundle.getmember(name).isfile())

    def test_path_escape_credentials_future_missing_and_duplicate_rejected(self):
        for name in ['../private', '/etc/passwd', '.local/credential',
                     'backend/db/goose/000026_future.sql', 'backend/db/goose/000025_duplicate.sql']:
            with self.subTest(name=name), self.assertRaises(ValueError):
                module.archive(self.files() | {name: b'forbidden'})
        files = self.files()
        del files[next(iter(files))]
        with self.assertRaises(ValueError):
            module.archive(files)

    def test_pinned_commit_not_working_tree(self):
        seen = []

        def fake_git(root, *args):
            seen.append(args)
            if args[0] == 'cat-file':
                return b'commit\n'
            if args[0] == 'ls-tree':
                return '\n'.join(n for n in self.files() if n not in module.BOOTSTRAP).encode()
            self.assertEqual(args[0], 'show')
            self.assertTrue(args[1].startswith(module.APP_COMMIT + ':'))
            return b'-- pinned content\n'

        with patch.object(module, 'git', side_effect=fake_git):
            files = module.source_files(Path('/unused'))
        self.assertEqual(len(files), 28)
        self.assertTrue(any(args[0] == 'ls-tree' and module.APP_COMMIT in args for args in seen))

    def test_existing_artifact_preserved_and_conflict_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = module.save(root, b'public archive')
            inode = path.stat().st_ino
            self.assertEqual(module.save(root, b'public archive'), path)
            self.assertEqual(path.stat().st_ino, inode)
            with self.assertRaises(ValueError):
                module.save(root, b'other archive')
            self.assertEqual(path.read_bytes(), b'public archive')
            self.assertEqual(list(path.parent.glob('.bundle-*')), [])

    def test_symlink_directory_and_artifact_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'other').mkdir()
            (root / '.local').symlink_to(root / 'other', target_is_directory=True)
            with self.assertRaises(ValueError):
                module.save(root, b'public')
            (root / '.local').unlink()
            path = module.save(root, b'public')
            path.unlink()
            path.symlink_to(root / 'missing')
            with self.assertRaises(ValueError):
                module.save(root, b'public')


if __name__ == '__main__':
    unittest.main()
