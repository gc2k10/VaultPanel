"""Synthetic diagnostics: isolated requests, private failures and failed probes."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import tempfile
from threading import Barrier
import unittest
from unittest.mock import mock_open, patch

import collectors
from config import Settings
import hardware
from read_observations import collect_observations, record
from telemetry import read_state, read_text


class ObservationTests(unittest.TestCase):
    def test_deduplication_nested_scopes_and_exception_reset(self):
        record('smart', 'disabled')  # No active request: no persistent record.
        with collect_observations() as outer:
            record('smart', 'disabled')
            record('smart', 'disabled')
            with collect_observations() as inner:
                record('dns', 'missing_tool')
            self.assertEqual([item['id'] for item in inner], ['dns'])
            self.assertEqual([item['id'] for item in outer], ['smart'])
            record('smart', 'timeout')
        self.assertEqual(len(outer), 2)
        with self.assertRaises(ValueError):
            with collect_observations():
                record('cpu_temperature', 'missing_source')
                raise ValueError('private exception')
        with collect_observations() as fresh:
            self.assertEqual(fresh, [])

    def test_concurrent_requests_do_not_share_observations(self):
        barrier = Barrier(2)

        def observe(source):
            with collect_observations() as observations:
                record(source, 'timeout')
                barrier.wait(timeout=3)
                return list(observations)

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(observe, 'smart')
            second = pool.submit(observe, 'dns')
            self.assertEqual([item['id'] for item in first.result()], ['smart'])
            self.assertEqual([item['id'] for item in second.result()], ['dns'])

    def test_unknown_values_are_not_interpolated(self):
        secret = '/private/secret-token@example.invalid'
        with collect_observations() as observations:
            record(secret, secret)
        self.assertNotIn(secret, json.dumps(observations))
        self.assertEqual(observations[0]['id'], 'telemetry')
        self.assertEqual(set(observations[0]), {'id', 'label', 'status', 'message', 'next_step'})


class CommandObservationTests(unittest.TestCase):
    def test_disabled_and_rejected_commands_never_execute(self):
        with patch('hardware.capture') as capture, collect_observations() as observations:
            hardware.read_command(['smartctl', '-a', '/dev/private'], enabled=False)
            for command in [['sudo', 'anything'], 'not a list', [[]]]:
                hardware.read_command(command, enabled=True)
            capture.assert_not_called()
        self.assertEqual({item['status'] for item in observations}, {'disabled', 'rejected'})
        self.assertNotIn('/dev/private', json.dumps(observations))

    def test_actual_boundary_failures_have_distinct_redacted_reasons(self):
        cases = [(FileNotFoundError('private path'), 'missing_tool'),
                 (PermissionError('secret details'), 'permission_denied'),
                 (subprocess.TimeoutExpired('private target', 3), 'timeout'),
                 (ValueError('private oversized data'), 'invalid_output'),
                 (OSError('private local failure'), 'read_failed')]
        for error, expected in cases:
            with self.subTest(expected=expected), patch('hardware.capture', side_effect=error), collect_observations() as observations:
                self.assertEqual(hardware.read_command(['smartctl', '-a', '/dev/private'], enabled=True), '')
            self.assertEqual(observations[0]['status'], expected)
            self.assertNotIn('private', json.dumps(observations).replace('private error details', ''))
            self.assertNotIn('secret details', json.dumps(observations))

    def test_exit_failure_does_not_guess_permissions_or_health(self):
        with patch('hardware.capture', return_value=(2, 'Permission denied: secret')), collect_observations() as observations:
            self.assertEqual(hardware.read_command(['smartctl', '-a', '/dev/private'], enabled=True), '')
        self.assertEqual(observations[0]['status'], 'command_failed')
        self.assertNotIn('secret', json.dumps(observations))
        for code in (0, 8, 16, 32):
            with patch('hardware.capture', return_value=(code, 'Critical Warning: 0x04')), collect_observations() as observations:
                self.assertEqual(hardware.read_command(['smartctl', '-a', '/dev/private'], enabled=True), 'Critical Warning: 0x04')
            self.assertEqual(observations, [])

    def test_empty_container_list_is_a_valid_command_result(self):
        with patch('hardware.capture', return_value=(0, '')), collect_observations() as observations:
            result = hardware.read_command_result(['docker', 'ps', '--format', '{{.Names}}'], enabled=True)
        self.assertEqual(result.status, 'available')
        self.assertEqual(observations, [])

    def test_failed_probe_prerequisites_remain_unknown(self):
        settings = Settings(command_reads=True, ping_target='example.invalid', dns_target='example.invalid')
        for error in (FileNotFoundError('private'), PermissionError('private'), subprocess.TimeoutExpired('private', 3)):
            with patch.object(collectors, 'settings', settings), patch('hardware.capture', side_effect=error), collect_observations() as observations:
                self.assertIsNone(collectors.check_internet())
                self.assertIsNone(collectors.check_dns())
            self.assertEqual(len(observations), 2)
        with patch.object(collectors, 'settings', replace(settings, command_reads=False)), patch('hardware.capture') as capture:
            self.assertIsNone(collectors.check_internet())
            self.assertIsNone(collectors.check_dns())
            capture.assert_not_called()

    def test_probe_negative_and_invalid_results_are_distinct(self):
        settings = Settings(command_reads=True, ping_target='example.invalid', dns_target='example.invalid')
        with patch.object(collectors, 'settings', settings):
            for method, code in [(collectors.check_internet, 1), (collectors.check_dns, 2)]:
                with patch('hardware.capture', return_value=(code, '')), collect_observations() as observations:
                    self.assertIs(method(), False)
                self.assertEqual(observations[0]['status'], 'probe_no_response')
            for method in [collectors.check_internet, collectors.check_dns]:
                with patch('hardware.capture', return_value=(0, 'unrecognized data')), collect_observations() as observations:
                    self.assertIsNone(method())
                self.assertEqual(observations[0]['status'], 'invalid_output')
            with patch('hardware.capture', return_value=(0, '1 packets received')):
                self.assertTrue(collectors.check_internet())
            with patch('hardware.capture', return_value=(0, '192.0.2.1 example.invalid')):
                self.assertTrue(collectors.check_dns())


class FileAndParserObservationTests(unittest.TestCase):
    def test_state_failures_keep_private_paths_out(self):
        for error, expected in [(FileNotFoundError('private'), 'missing_source'),
                                (PermissionError('private'), 'permission_denied')]:
            with patch('telemetry.os.open', side_effect=error), collect_observations() as observations:
                self.assertEqual(read_text('/private/example', source='led_state'), '')
            self.assertEqual(observations[0]['status'], expected)
            self.assertNotIn('/private/example', json.dumps(observations))
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'private.json'
            for content in ['not json', '[]', '{"private":"value"}']:
                source.write_text(content)
                with collect_observations() as observations:
                    self.assertEqual(read_state(source, source='led_state'), {})
                self.assertEqual(observations[0]['status'], 'invalid_output')
                self.assertNotIn(folder, json.dumps(observations))

    def test_cpu_and_smart_invalid_formats_are_observable(self):
        with patch.object(collectors, 'run', return_value='unexpected'), patch('builtins.open', mock_open(read_data='malformed')), collect_observations() as observations:
            self.assertIsNone(collectors.get_cpu_temp())
        self.assertEqual([(item['id'], item['status']) for item in observations], [('cpu_temperature_command', 'invalid_output'), ('cpu_temperature', 'invalid_output')])
        with patch.object(collectors, 'settings', Settings(smart_devices=('/dev/example',))), patch.object(collectors, 'run', return_value='unrecognized'), collect_observations() as observations:
            self.assertIsNone(collectors.smart_temperature('/dev/example'))
            self.assertEqual(collectors.smart_health('/dev/example'), 'unknown')
        self.assertEqual({item['id'] for item in observations}, {'smart_temperature', 'smart_health'})

    def test_snapshot_permissions_are_not_misreported_as_missing(self):
        with patch.object(collectors, 'settings', Settings(snapshot_dir='/private/example')), patch('os.listdir', side_effect=PermissionError('private')), collect_observations() as observations:
            self.assertIsNone(collectors.get_snapshot_info()['snapshot_count'])
        self.assertEqual(observations[0]['status'], 'permission_denied')
        self.assertNotIn('/private/example', json.dumps(observations))

    def test_incomplete_btrfs_evidence_is_unverified_not_malformed(self):
        with patch.object(collectors, 'run', side_effect=['Label: none uuid: example', 'Status: running']), collect_observations() as observations:
            self.assertIsNone(collectors.btrfs_status()['healthy'])
        self.assertEqual(observations[0]['status'], 'unverified')

    def test_mdraid_failure_is_redacted(self):
        for error, expected in [(PermissionError('private'), 'permission_denied'), (FileNotFoundError('private'), 'missing_source')]:
            with patch('builtins.open', side_effect=error), collect_observations() as observations:
                self.assertEqual(hardware.read_mdstat(enabled=True), '')
            self.assertEqual(observations[0]['status'], expected)

    def test_empty_docker_list_is_inactive_but_failure_is_unknown(self):
        service = {'name': 'Example', 'docker': 'example', 'port': None, 'panel': None}
        settings = Settings(command_reads=True, services=(service,))
        with patch.object(collectors, 'settings', settings), patch.object(collectors, 'SERVICES', settings.services):
            for result, expected in [(hardware.ReadResult('', 'available', 0), False),
                                     (hardware.ReadResult('example-other', 'available', 0), False),
                                     (hardware.ReadResult('', 'command_failed', 1), None)]:
                with patch.object(collectors, 'read_command_result', return_value=result):
                    self.assertIs(collectors.get_services()['services'][0]['active'], expected)

    def test_no_configured_services_does_not_call_docker(self):
        with patch.object(collectors, 'SERVICES', ()), patch.object(collectors, 'run') as run, patch.object(collectors, 'read_command_result') as command, collect_observations() as observations:
            self.assertEqual(collectors.get_services(), {'services': []})
            run.assert_not_called()
            command.assert_not_called()
        self.assertEqual([(item['id'], item['status']) for item in observations], [('services', 'not_configured')])
