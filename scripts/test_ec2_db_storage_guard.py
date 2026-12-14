"""Fault checks use fictional files/mount records; never touch a running DB."""
from contextlib import redirect_stderr, redirect_stdout
import copy
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import stat
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('storage_guard',
    Path(__file__).with_name('ec2-db-storage-guard.py'))
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)
FICTIONAL_UUID = '00000000-0000-0000-0000-000000000001'


class MountContract(unittest.TestCase):
    def setUp(self):
        self.payload = {'filesystems': [{'target': str(guard.MOUNT), 'uuid': FICTIONAL_UUID,
            'fstype': 'ext4', 'fsroot': '/', 'options': 'rw,relatime'}]}

    def test_expected_filesystem(self):
        guard.validate_mount(FICTIONAL_UUID, self.payload)

    def test_missing_ambiguous_or_malformed_mount(self):
        for payload in [None, {}, {'filesystems': []}, {'filesystems': [None]},
                        {'filesystems': self.payload['filesystems'] * 2}]:
            with self.subTest(payload=payload), self.assertRaises(guard.Rejected):
                guard.validate_mount(FICTIONAL_UUID, payload)

    def test_rejects_wrong_disk_location_type_and_read_only(self):
        cases = [('uuid', '00000000-0000-0000-0000-000000000002'),
                 ('target', '/'), ('fstype', 'tmpfs'), ('fsroot', '/subdir'),
                 ('options', 'ro,relatime'), ('options', 'rw,ro'), ('options', None)]
        for key, value in cases:
            payload = copy.deepcopy(self.payload)
            payload['filesystems'][0][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(guard.Rejected):
                guard.validate_mount(FICTIONAL_UUID, payload)


class ProtectedFiles(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.file = self.root / 'db-volume-uuid'
        self.file.write_text(FICTIONAL_UUID + '\n')
        self.file.chmod(0o600)

    def read(self):
        return guard.read_private_uuid(self.file, owner=os.getuid())

    def test_valid_private_configuration(self):
        self.assertEqual(self.read(), FICTIONAL_UUID)

    def test_rejects_missing_public_or_wrong_owner_configuration(self):
        self.file.unlink()
        with self.assertRaises(OSError):
            self.read()
        self.file.write_text(FICTIONAL_UUID)
        self.file.chmod(0o644)
        with self.assertRaises(guard.Rejected):
            self.read()
        self.file.chmod(0o600)
        with self.assertRaises(guard.Rejected):
            guard.read_private_uuid(self.file, owner=os.getuid() + 1)

    def test_rejects_public_parent_and_symlink(self):
        self.root.chmod(0o755)
        with self.assertRaises(guard.Rejected):
            self.read()
        self.root.chmod(0o700)
        self.file.unlink()
        target = self.root / 'other'
        target.write_text(FICTIONAL_UUID)
        self.file.symlink_to(target)
        with self.assertRaises(OSError):
            self.read()

    def test_rejects_empty_multiple_non_ascii_and_oversized_values(self):
        for value in ['', FICTIONAL_UUID + '\n\n', FICTIONAL_UUID + '\nother',
                      '架空', '0' * 300]:
            self.file.write_text(value)
            with self.subTest(value=value), self.assertRaises((guard.Rejected, ValueError)):
                self.read()


class DataLocation(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.mount = Path(self.directory.name) / 'db'
        self.data = self.mount / 'postgresql/18/main'
        self.data.mkdir(parents=True, mode=0o700)
        for name in ['base', 'global', 'pg_wal', 'pg_tblspc']:
            (self.data / name).mkdir()
        (self.data / 'PG_VERSION').write_bytes(b'18\n')

    def check(self):
        guard.validate_data(self.data, self.mount, os.getuid())

    def test_accepts_expected_initial_data(self):
        self.check()

    def test_rejects_public_directory_or_wrong_version(self):
        self.data.chmod(0o755)
        with self.assertRaises(guard.Rejected):
            self.check()
        self.data.chmod(0o700)
        (self.data / 'PG_VERSION').write_bytes(b'19\n')
        with self.assertRaises(guard.Rejected):
            self.check()

    def test_rejects_data_and_wal_symlinks(self):
        (self.data / 'pg_wal').rmdir()
        (self.data / 'pg_wal').symlink_to(self.data / 'base', target_is_directory=True)
        with self.assertRaises(guard.Rejected):
            self.check()
        (self.data / 'pg_wal').unlink()
        (self.data / 'pg_wal').mkdir()
        with self.assertRaises(guard.Rejected):
            guard.validate_data(self.data / 'base', self.mount, os.getuid())

    def test_rejects_version_symlink_and_tablespaces(self):
        version = self.data / 'PG_VERSION'
        version.unlink()
        version.symlink_to(self.data / 'base')
        with self.assertRaises(OSError):
            self.check()
        version.unlink()
        version.write_bytes(b'18\n')
        (self.data / 'pg_tblspc' / 'fictional').touch()
        with self.assertRaises(guard.Rejected):
            self.check()

    def test_rejects_wal_on_a_different_filesystem(self):
        actual = Path.lstat

        def changed_device(path):
            info = actual(path)
            if path == self.data / 'pg_wal':
                fields = list(info)
                fields[stat.ST_DEV] += 1
                return os.stat_result(fields)
            return info

        with patch.object(Path, 'lstat', autospec=True, side_effect=changed_device):
            with self.assertRaisesRegex(guard.Rejected, 'data_storage_escape'):
                self.check()


class ErrorOutput(unittest.TestCase):
    def test_does_not_print_external_error_or_identity(self):
        failures = [OSError(FICTIONAL_UUID), ValueError(FICTIONAL_UUID),
                    subprocess.TimeoutExpired(FICTIONAL_UUID, 5)]
        for failure in failures:
            stdout, stderr = io.StringIO(), io.StringIO()
            with self.subTest(failure=type(failure)), patch.object(guard.sys, 'argv', ['guard']), \
                    patch.object(guard, 'check_storage', side_effect=failure), \
                    redirect_stdout(stdout), redirect_stderr(stderr):
                self.assertEqual(guard.main(), 1)
            self.assertEqual(stdout.getvalue(), '')
            self.assertNotIn(FICTIONAL_UUID, stderr.getvalue())
            self.assertIn('inspection_failed', stderr.getvalue())


if __name__ == '__main__':
    unittest.main()
