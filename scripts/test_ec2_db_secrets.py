#!/usr/bin/env python3
"""Private temporary-file tests only. No SSH, production paths, DB or AWS."""
import contextlib
import fcntl
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location('ec2_secrets', Path(__file__).with_name('ec2-db-secrets.py'))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class SecretTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.parent = Path(self.temp.name)
        self.parent.chmod(0o700)
        self.owner = os.geteuid()
        self.target = self.parent / 'secrets'

    def prepare(self):
        module.prepare(self.parent, self.owner)

    def check(self):
        module.check(self.parent, self.owner)

    def files(self):
        return [self.target / name for name in module.NAMES]

    def test_generation_protection_distinct_and_reexecution_preserves(self):
        self.prepare()
        self.check()
        old = [(p.read_bytes(), p.stat().st_ino, p.stat().st_mtime_ns) for p in self.files()]
        self.assertEqual(len(set(x[0] for x in old)), 4)
        self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), 0o700)
        for p in self.files():
            self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
        self.prepare()
        self.assertEqual(old, [(p.read_bytes(), p.stat().st_ino, p.stat().st_mtime_ns) for p in self.files()])

    def test_check_does_not_create_any_file(self):
        with self.assertRaises(FileNotFoundError):
            self.check()
        self.assertEqual(list(self.parent.iterdir()), [])

    def test_missing_file_is_not_regenerated(self):
        self.prepare()
        saved = self.files()[0].read_bytes()
        self.files()[-1].unlink()
        with self.assertRaisesRegex(module.Rejected, 'partial_credentials_manual_recovery'):
            self.prepare()
        self.assertEqual(saved, self.files()[0].read_bytes())
        self.assertFalse(self.files()[-1].exists())

    def test_existing_empty_directory_is_not_reinitialized(self):
        self.target.mkdir(mode=0o700)
        with self.assertRaisesRegex(module.Rejected, 'partial_credentials_manual_recovery'):
            self.prepare()
        self.assertEqual(list(self.target.iterdir()), [])

    def test_invalid_existing_file_blocks_creation_before_partial_changes(self):
        self.prepare()
        self.files()[0].unlink()
        self.files()[-1].write_bytes(b'fictional-invalid')
        with self.assertRaisesRegex(module.Rejected, 'file_format'):
            self.prepare()
        self.assertFalse(self.files()[0].exists())

    def test_symlink_secret_and_directory_rejected(self):
        self.prepare()
        p = self.files()[0]
        p.unlink()
        p.symlink_to(self.files()[1])
        with self.assertRaises(OSError):
            self.prepare()
        p.unlink()
        self.target.rename(self.parent / 'saved')
        self.target.symlink_to(self.parent / 'saved', target_is_directory=True)
        with self.assertRaisesRegex(module.Rejected, 'directory_protection'):
            self.prepare()

    def test_permissions_and_owner_rejected(self):
        self.prepare()
        for p in [self.parent, self.target, self.files()[0]]:
            old = p.stat().st_mode & 0o777
            p.chmod(old | 0o040)
            with self.assertRaises(module.Rejected):
                self.check()
            p.chmod(old)
        with self.assertRaisesRegex(module.Rejected, 'directory_protection'):
            module.check(self.parent, self.owner + 1)
        with self.assertRaisesRegex(module.Rejected, 'file_protection'):
            module.read_secret(self.files()[0], self.owner + 1)

    def test_fifo_and_hardlink_rejected(self):
        self.prepare()
        p = self.files()[0]
        p.unlink()
        os.mkfifo(p, 0o600)
        with self.assertRaisesRegex(module.Rejected, 'file_protection'):
            self.check()
        p.unlink()
        os.link(self.files()[1], p)
        with self.assertRaisesRegex(module.Rejected, 'file_protection'):
            self.check()

    def test_invalid_formats(self):
        self.prepare()
        p = self.files()[0]
        for value in [b'', b'x' * 43, b'x' * 43 + b'\n\n', b'x' * 200,
                      b'\xff' * 43 + b'\n', b' ' * 43 + b'\n']:
            with self.subTest(length=len(value)):
                p.write_bytes(value)
                with self.assertRaisesRegex(module.Rejected, 'file_format'):
                    self.check()

    def test_duplicate_credentials_rejected(self):
        self.prepare()
        self.files()[0].write_bytes(self.files()[1].read_bytes())
        with self.assertRaisesRegex(module.Rejected, 'credentials_must_differ'):
            self.prepare()

    def test_concurrent_preparation_rejected(self):
        self.prepare()
        with (self.parent / '.db-secrets.lock').open('r+') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(module.Rejected, 'another_preparation_running'):
                self.prepare()

    def test_unsafe_lock_rejected(self):
        self.prepare()
        (self.parent / '.db-secrets.lock').chmod(0o644)
        with self.assertRaisesRegex(module.Rejected, 'lock_protection'):
            self.prepare()

    def test_interrupted_write_kept_and_retry_does_not_repair(self):
        def failed_open(fd, mode):
            os.close(fd)
            raise OSError('synthetic-private-marker')

        with patch.object(module.os, 'fdopen', side_effect=failed_open):
            with self.assertRaises(OSError):
                self.prepare()
        self.assertTrue(self.files()[0].exists())
        self.assertEqual(self.files()[0].read_bytes(), b'')
        with self.assertRaisesRegex(module.Rejected, 'file_format'):
            self.prepare()

    def test_cli_root_required_and_external_errors_redacted(self):
        for uid, failure in [(1, None), (0, OSError('synthetic-private-marker'))]:
            output = io.StringIO()
            with patch.object(module.os, 'geteuid', return_value=uid), \
                    patch.object(module, 'check', side_effect=failure), \
                    patch.object(sys, 'argv', ['ec2-db-secrets.py']), \
                    contextlib.redirect_stdout(output):
                self.assertEqual(module.main(), 1)
            data = json.loads(output.getvalue())
            self.assertEqual(data['result'], 'rejected')
            self.assertNotIn('synthetic-private-marker', output.getvalue())


if __name__ == '__main__':
    unittest.main()
