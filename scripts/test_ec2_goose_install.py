#!/usr/bin/env python3
"""Test pinned Goose installation with fictional temporary executables."""
import hashlib
import importlib.util
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location(
    'goose_install', Path(__file__).with_name('install-ec2-goose.py'))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class GooseInstallTests(unittest.TestCase):
    def source(self, directory, content=b'fictional goose executable'):
        path = Path(directory) / 'goose'
        path.write_bytes(content)
        path.chmod(0o600)
        return path, hashlib.sha256(content).hexdigest()

    def runner(self, *args, **kwargs):
        return type('Result', (), {
            'returncode': 0, 'stdout': 'goose version: v3.29.0\n', 'stderr': ''})()

    def test_installs_verified_pinned_binary_once_and_preserves_it(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, digest = self.source(root)
            destination_dir = root / 'libexec'
            destination_dir.mkdir(mode=0o755)
            with patch.object(module.os, 'geteuid', return_value=os.geteuid()):
                self.assertTrue(module.install(source, destination_dir / 'goose',
                                               owner=os.geteuid(), run=self.runner,
                                               expected=digest, temporary_root=temporary))
                target = destination_dir / 'goose'
                inode = target.stat().st_ino
                self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o755)
                self.assertFalse(module.install(source, target, owner=os.geteuid(),
                                                run=self.runner, expected=digest,
                                                temporary_root=temporary))
                self.assertEqual(target.stat().st_ino, inode)

    def test_rejects_hash_version_and_existing_conflicts(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, digest = self.source(root)
            target_dir = root / 'libexec'
            target_dir.mkdir(mode=0o755)
            with self.assertRaises(module.Rejected):
                module.verify_binary(source, run=self.runner, expected='0' * 64,
                                     temporary_root=temporary)
            wrong_version = lambda *args, **kwargs: type('Result', (), {
                'returncode': 0, 'stdout': 'goose version: v3.30.0', 'stderr': ''})()
            with self.assertRaises(module.Rejected):
                module.verify_binary(source, run=wrong_version, expected=digest,
                                     temporary_root=temporary)
            target = target_dir / 'goose'
            target.write_bytes(b'other binary')
            target.chmod(0o755)
            with patch.object(module.os, 'geteuid', return_value=os.geteuid()):
                with self.assertRaises(module.Rejected):
                    module.install(source, target, owner=os.geteuid(),
                                   run=self.runner, expected=digest,
                                   temporary_root=temporary)
            self.assertEqual(target.read_bytes(), b'other binary')

    def test_rejects_symlink_source_and_destination(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, digest = self.source(root)
            link = root / 'source-link'
            link.symlink_to(source)
            with self.assertRaises(module.Rejected):
                module.verify_binary(link, run=self.runner, expected=digest,
                                     temporary_root=temporary)
            target_dir = root / 'libexec'
            target_dir.mkdir(mode=0o755)
            target = target_dir / 'goose'
            target.symlink_to(source)
            with patch.object(module.os, 'geteuid', return_value=os.geteuid()):
                with self.assertRaises(module.Rejected):
                    module.install(source, target, owner=os.geteuid(),
                                   run=self.runner, expected=digest,
                                   temporary_root=temporary)


if __name__ == '__main__':
    unittest.main()
