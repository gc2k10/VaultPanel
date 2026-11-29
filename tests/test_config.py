"""Offline profile validation; all inputs are synthetic and local."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from config import ConfigurationError, MAX_CONFIG_BYTES, Settings

ROOT = Path(__file__).resolve().parents[1]


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.profile = Path(self.temp.name) / 'synthetic.json'

    def load(self, data, **overrides):
        self.profile.write_text(json.dumps(data), encoding='utf-8')
        return Settings.from_env({'VAULTPANEL_CONFIG': str(self.profile), **overrides})

    def cli(self, *args, **overrides):
        env = {key: value for key, value in os.environ.items() if not key.startswith(('VAULTPANEL_', 'PYTHON'))}
        env.update(overrides)
        return subprocess.run([sys.executable, '-B', str(ROOT / 'scripts/check-config.py'), *args],
                              env=env, capture_output=True, text=True, timeout=10)

    def test_example_is_safe_defaults_and_defaults_do_not_open_files(self):
        self.assertEqual(Settings.from_env({'VAULTPANEL_CONFIG': str(ROOT / 'config.example.json')}), Settings())
        with patch('config.os.open', side_effect=AssertionError('Unexpected read')):
            self.assertEqual(Settings.from_env({}), Settings())

    def test_file_and_environment_precedence_preserve_explicit_empty_values(self):
        result = self.load({'storage_mount': '/example', 'smart_devices': ['/dev/example'],
                            'command_reads': True, 'mdraid_reads': True,
                            'services': [{'name': 'Example', 'systemd': 'example.service', 'description': 'An example'}],
                            'ping_target': 'example.test'},
                           VAULTPANEL_SMART_DEVICES='', VAULTPANEL_COMMAND_READS='false',
                           VAULTPANEL_SERVICES='[]', VAULTPANEL_PING_TARGET='')
        self.assertEqual(result.storage_mount, '/example')
        self.assertTrue(result.mdraid_reads)
        self.assertFalse(result.command_reads)
        self.assertEqual((result.smart_devices, result.services, result.ping_target), ((), (), ''))

    def test_services_normalize_without_mutating_input_and_reject_ambiguous_fields(self):
        profile = {'services': [{'name': 'Example', 'docker': 'example', 'description': 'Purpose'}]}
        result = self.load(profile)
        self.assertIsNone(result.services[0]['port'])
        self.assertIsNone(result.services[0]['panel'])
        self.assertNotIn('panel', profile['services'][0])
        for service in [
            {'name': 'Example', 'docker': 'example', 'systemd': 'example'},
            {'name': 'Example', 'docker': 'example', 'port': True},
            {'name': 'Example', 'docker': 'example', 'description': 42},
            {'name': '', 'docker': 'example'},
            {'name': 'Example', 'docker': 'example', 'unexpected-secret': 'private'},
        ]:
            with self.subTest(service=service), self.assertRaises(ConfigurationError):
                self.load({'services': [service]})

    def test_rejects_invalid_types_unknown_fields_and_file_secrets_without_echoing(self):
        invalid = [[], {'unknown-private-value': 'secret'}, {'access_token': 'secret'},
                   {'VAULTPANEL_ACCESS_TOKEN': 'secret'}, {'command_reads': 'true'},
                   {'mdraid_reads': 1}, {'smart_devices': '/dev/example'},
                   {'smart_devices': [None]}, {'storage_mount': 'secret'},
                   {'snapshot_dir': False}, {'state_dir': ''}, {'state_dir': '\u0000secret'},
                   {'services': {}}, {'ping_target': 'https://secret.test'}, {'dns_target': None}]
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(ConfigurationError) as error:
                self.load(value)
            self.assertNotIn('secret', str(error.exception))
            self.assertNotIn(str(self.profile), str(error.exception))

    def test_invalid_file_is_rejected_even_when_environment_would_override(self):
        with self.assertRaises(ConfigurationError):
            self.load({'command_reads': 'incorrect'}, VAULTPANEL_COMMAND_READS='false')

    def test_malformed_duplicate_and_deep_json_errors_are_redacted(self):
        cases = [b'{"private-token":"secret",', b'{"command_reads":false,"command_reads":true}',
                 b'\xff', (b'[' * 2000) + (b']' * 2000)]
        for data in cases:
            self.profile.write_bytes(data)
            with self.subTest(data=data[:40]), self.assertRaises(ConfigurationError) as error:
                Settings.from_env({'VAULTPANEL_CONFIG': str(self.profile)})
            self.assertNotIn('secret', str(error.exception))

    def test_file_is_bounded_regular_and_not_a_symlink(self):
        self.profile.write_bytes(b' ' * (MAX_CONFIG_BYTES + 1))
        link = Path(self.temp.name) / 'link.json'
        link.symlink_to(self.profile)
        fifo = Path(self.temp.name) / 'pipe'
        os.mkfifo(fifo)
        for path in (self.profile, link, fifo, Path(self.temp.name), Path(self.temp.name) / 'missing'):
            with self.subTest(kind=path.name), self.assertRaises(ConfigurationError) as error:
                Settings.from_env({'VAULTPANEL_CONFIG': str(path)})
            self.assertNotIn(str(path), str(error.exception))
        with patch('config.os.open', side_effect=PermissionError('private permission details')):
            with self.assertRaises(ConfigurationError) as error:
                Settings.from_env({'VAULTPANEL_CONFIG': '/private-synthetic-config'})
            self.assertNotIn('private', str(error.exception))

    def test_secret_is_environment_only_and_not_in_repr(self):
        result = self.load({}, VAULTPANEL_ACCESS_TOKEN='synthetic-private-token')
        self.assertEqual(result.access_token, 'synthetic-private-token')
        self.assertNotIn('synthetic-private-token', repr(result))

    def test_cli_reports_safe_counts_and_flags_and_no_private_values(self):
        self.load({'storage_mount': '/private-synthetic-mount', 'smart_devices': ['/dev/private_example'],
                   'services': [{'name': 'Private Example', 'systemd': 'private_example.service'}],
                   'ping_target': 'private-synthetic.test'})
        result = self.cli('--config', str(self.profile), '--json', VAULTPANEL_ACCESS_TOKEN='synthetic-private-token')
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report['service_count'], 1)
        self.assertEqual(report['smart_device_count'], 1)
        self.assertTrue(report['access_token_configured'])
        self.assertFalse(report['hardware_checked'])
        self.assertNotIn('private', result.stdout.lower())
        self.assertEqual(result.stderr, '')

    def test_cli_invalid_configuration_returns_nonzero_without_traceback(self):
        self.profile.write_text('{"secret-value":', encoding='utf-8')
        result = self.cli('--config', str(self.profile), '--json')
        self.assertEqual(result.returncode, 2)
        self.assertFalse(json.loads(result.stdout)['valid'])
        self.assertNotIn('secret-value', result.stdout)
        self.assertEqual(result.stderr, '')
        result = self.cli('--json', VAULTPANEL_COMMAND_READS='synthetic-secret')
        self.assertEqual(result.returncode, 2)
        self.assertNotIn('synthetic-secret', result.stdout)

    def test_validation_never_runs_commands_or_network_with_reads_enabled(self):
        self.load({'command_reads': True, 'mdraid_reads': True, 'storage_mount': '/does-not-exist',
                   'smart_devices': ['/dev/does_not_exist'], 'ping_target': 'example.test'})
        with (patch('subprocess.Popen', side_effect=AssertionError('Unexpected process')),
              patch('socket.socket', side_effect=AssertionError('Unexpected network'))):
            result = Settings.from_env({'VAULTPANEL_CONFIG': str(self.profile)})
        self.assertTrue(result.command_reads)
        self.assertTrue(result.mdraid_reads)


if __name__ == '__main__':
    unittest.main()
