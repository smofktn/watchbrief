#!/usr/bin/env python3
"""Test SCRAM and private secret-file handling with fictional temporary values."""
import base64
import hashlib
import hmac
import importlib.util
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location('roles', Path(__file__).with_name('ec2-db-provision-roles.py'))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class RolePreparationTests(unittest.TestCase):
    def test_cli_help_runs_without_database_access(self):
        result = subprocess.run(
            [sys.executable, str(Path(__file__).with_name('ec2-db-provision-roles.py')), '--help'],
            capture_output=True, text=True, timeout=5,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('{provision,check}', result.stdout)

    def test_scram_verifier_derivation_and_unique_salts(self):
        password = b'fictional-password-123456789012345678901234'
        salt = bytes(range(16))
        verifier = module.scram_verifier(password, salt=salt)
        match = __import__('re').fullmatch(
            r'SCRAM-SHA-256\$4096:([A-Za-z0-9+/]+=*)\$([A-Za-z0-9+/]+=*):([A-Za-z0-9+/]+=*)',
            verifier)
        self.assertIsNotNone(match)
        salt_value = base64.b64decode(match[1])
        salted = hashlib.pbkdf2_hmac('sha256', password, salt_value, 4096)
        client = hmac.new(salted, b'Client Key', hashlib.sha256).digest()
        self.assertEqual(base64.b64decode(match[2]), hashlib.sha256(client).digest())
        self.assertEqual(base64.b64decode(match[3]), hmac.new(salted, b'Server Key', hashlib.sha256).digest())
        self.assertNotEqual(verifier, module.scram_verifier(password, salt=bytes(reversed(range(16)))))
        self.assertNotIn(password.decode(), verifier)

    def test_rejects_bad_password_format_and_iteration_count(self):
        for password in [b'', b'not-the-generated-format', b'x' * 100]:
            with self.subTest(length=len(password)), self.assertRaises(module.Rejected):
                module.scram_verifier(password)
        with self.assertRaises(module.Rejected):
            module.scram_verifier(b'x' * 43, iterations=100)

    def test_secret_file_protection_format_and_symlink(self):
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            parent.chmod(0o700)
            path = parent / 'secret'
            path.write_bytes(b'x' * 43 + b'\n')
            path.chmod(0o600)
            self.assertEqual(module.safe_file(path, os.geteuid()), bytearray(b'x' * 43))
            path.chmod(0o640)
            with self.assertRaises(module.Rejected):
                module.safe_file(path, os.geteuid())
            path.unlink()
            path.symlink_to(parent / 'missing')
            with self.assertRaises(OSError):
                module.safe_file(path, os.geteuid())

    def test_preflight_requires_existing_empty_database_and_absent_roles(self):
        with patch.object(module, 'runner', return_value=['runuser', '-u', 'postgres', '--', 'psql']), \
                patch.object(module.subprocess, 'run') as run:
            run.return_value = type('Result', (), {'returncode': 0, 'stdout': 'true|0|0|0\n'})()
            module.preflight()
            run.return_value.stdout = 'true|6|0|0\n'
            with self.assertRaisesRegex(module.Rejected, 'database_not_empty_or_roles_exist'):
                module.preflight()

    def test_runtime_permission_probes_use_rollback_and_expect_denials(self):
        with patch.object(module, 'run_psql', return_value=type('Result', (), {
                'returncode': 0, 'stdout': ''})()) as run_psql, \
                patch.object(module.subprocess, 'run', return_value=type('Result', (), {
                    'returncode': 3, 'stdout': '', 'stderr': 'ERROR:  42501: permission denied'})()) as run:
            module.verify_permission_operations({}, Path('/run/fictional-pgpass'))
        allowed_sql = run_psql.call_args.args[0]
        self.assertIn('BEGIN;', allowed_sql)
        self.assertIn('ROLLBACK;', allowed_sql)
        self.assertIn('DELETE FROM app.auth_sessions WHERE user_id=', allowed_sql)
        for role in ('watchbrief_api', 'watchbrief_user_creator', 'watchbrief_password_resetter'):
            self.assertIn('SET LOCAL ROLE ' + role, allowed_sql)
        self.assertEqual(run.call_count, 12)
        for call in run.call_args_list:
            arguments = call.args[0]
            self.assertIn('-v', arguments)
            self.assertIn('ON_ERROR_STOP=1', arguments)
            self.assertEqual(call.kwargs['env']['PGPASSFILE'], '/run/fictional-pgpass')

    def test_permission_probe_stops_if_expected_operation_fails_or_denial_is_allowed(self):
        with patch.object(module, 'run_psql', return_value=type('Result', (), {
                'returncode': 1, 'stdout': '', 'stderr': ''})()), \
                patch.object(module.subprocess, 'run') as run:
            with self.assertRaisesRegex(module.Rejected, 'allowed_role_operation_failed'):
                module.verify_permission_operations({}, Path('/run/fictional-pgpass'))
            run.assert_not_called()
        with patch.object(module, 'run_psql', return_value=type('Result', (), {
                'returncode': 0, 'stdout': ''})()), \
                patch.object(module.subprocess, 'run', return_value=type('Result', (), {
                    'returncode': 0, 'stdout': '', 'stderr': ''})()):
            with self.assertRaisesRegex(module.Rejected, 'forbidden_role_operation_was_allowed'):
                module.verify_permission_operations({}, Path('/run/fictional-pgpass'))

if __name__ == '__main__':
    unittest.main()
