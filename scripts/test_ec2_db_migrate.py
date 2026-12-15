#!/usr/bin/env python3
"""Test EC2 migration gating and read-only status handling."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location(
    'ec2_migrate', Path(__file__).with_name('ec2-db-migrate.py'))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class MigrationTests(unittest.TestCase):
    def test_pristine_status_does_not_call_goose(self):
        with tempfile.TemporaryDirectory() as temporary:
            lock_dir = Path(temporary) / 'lock'
            lock_dir.mkdir(mode=0o755)
            lock = lock_dir / 'migration.lock'
            fake_lock = lambda: os.open(lock, os.O_RDWR | os.O_CREAT, 0o600)
            with patch.object(module, 'LOCK', lock), \
                    patch.object(module, 'artifact_migrations', return_value=[]), \
                    patch.object(module, 'goose_binary'), \
                    patch.object(module.os, 'geteuid', return_value=0), \
                    patch.object(module, 'lock_file', side_effect=fake_lock), \
                    patch.object(module, 'read_secret', return_value=bytearray(b'fictional')), \
                    patch.object(module, 'current_state', return_value=(False, 0)), \
                    patch.object(module, 'run_goose') as run_goose:
                result = module.execute('status')
            self.assertEqual(result['pending_migrations'], 25)
            self.assertEqual(result['version'], 0)
            run_goose.assert_not_called()

    def test_existing_ledger_status_uses_read_command(self):
        with tempfile.TemporaryDirectory() as temporary:
            lock_dir = Path(temporary) / 'lock'
            lock_dir.mkdir(mode=0o755)
            lock = lock_dir / 'migration.lock'
            fake_lock = lambda: os.open(lock, os.O_RDWR | os.O_CREAT, 0o600)
            with patch.object(module, 'LOCK', lock), \
                    patch.object(module, 'artifact_migrations', return_value=[]), \
                    patch.object(module, 'goose_binary'), \
                    patch.object(module.os, 'geteuid', return_value=0), \
                    patch.object(module, 'lock_file', side_effect=fake_lock), \
                    patch.object(module, 'read_secret', return_value=bytearray(b'fictional')), \
                    patch.object(module, 'current_state', return_value=(True, 7)), \
                    patch.object(module, 'run_goose', return_value='status output') as run_goose:
                result = module.execute('status')
            self.assertEqual(result['goose_output'], 'status output')
            run_goose.assert_called_once_with('status')

    def test_current_state_rejects_incomplete_or_down_history(self):
        cases = ['0|-1|-1|false', '1|1|1|true', '2|0|2|false', '2|0|2|true']
        for state in cases:
            with self.subTest(state=state), \
                    patch.object(module, 'run_psql', side_effect=['t', 't', state]):
                with self.assertRaises(module.Rejected):
                    module.current_state(bytearray(b'fictional'))

    def test_pristine_state_requires_empty_application_schemas(self):
        with patch.object(module, 'run_psql', side_effect=['t', 'f', '1']):
            with self.assertRaisesRegex(module.Rejected, 'database_without_ledger_is_not_empty'):
                module.current_state(bytearray(b'fictional'))

    def test_migration_only_exposes_up_and_status_or_version(self):
        for command in ['down', 'down-to', 'reset', 'redo', 'up-to']:
            with self.subTest(command=command), patch.object(sys, 'argv', ['ec2-db-migrate.py', command]):
                with self.assertRaises(module.Rejected):
                    module.main()

    def test_failed_goose_output_is_suppressed(self):
        with patch.object(module.subprocess, 'run', return_value=type('Result', (), {
                'returncode': 1, 'stdout': 'private diagnostic', 'stderr': 'credential detail'})()):
            with patch.object(module, 'GOOSE', Path('/fake/goose')), \
                    patch.object(module, 'read_secret', return_value=bytearray(b'fictional')):
                with self.assertRaisesRegex(module.Rejected, 'migration_failed_inspect_before_retry'):
                    module.run_goose('up', temporary_root='/tmp')


if __name__ == '__main__':
    unittest.main()
