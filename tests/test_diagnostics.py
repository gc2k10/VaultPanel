import json
import pathlib
import stat
import types
import unittest
from unittest.mock import patch

from config import Settings
import diagnostics


class DiagnosticsTests(unittest.TestCase):
    def setUp(self):
        # Neither machine-specific files nor tools participate in these tests.
        self.stat = patch.object(diagnostics.os, 'stat', side_effect=FileNotFoundError)
        self.lstat = patch.object(diagnostics.os, 'lstat', side_effect=FileNotFoundError)
        self.glob = patch.object(diagnostics.glob, 'glob', return_value=[])
        self.which = patch.object(diagnostics.shutil, 'which', return_value=None)
        for item in (self.stat, self.lstat, self.glob, self.which):
            item.start()
            self.addCleanup(item.stop)

    @staticmethod
    def by_id(settings):
        return {check['id']: check for check in diagnostics.get_diagnostics(settings)['checks']}

    def test_defaults_explain_disabled_and_unconfigured_without_execution(self):
        with patch('subprocess.Popen', side_effect=AssertionError('command executed')), \
             patch('socket.socket', side_effect=AssertionError('network opened')), \
             patch('builtins.open', side_effect=AssertionError('file opened')):
            report = diagnostics.get_diagnostics(Settings())
        self.assertEqual(report['kind'], 'preflight')
        self.assertIs(report['read_only'], True)
        checks = {check['id']: check for check in report['checks']}
        for name in ('smart', 'snapshots', 'services_systemd', 'services_docker', 'ping', 'dns'):
            self.assertEqual(checks[name]['status'], 'not_configured', name)
        for name in ('btrfs', 'mdraid'):
            self.assertEqual(checks[name]['status'], 'disabled', name)
        self.assertEqual(checks['fan_rpm']['status'], 'missing_source')
        diagnostics.shutil.which.assert_not_called()

    def test_configured_commands_remain_disabled_until_opted_in(self):
        settings = Settings(smart_devices=('/dev/example',), services=({'systemd': 'example'},),
                            ping_target='example.test', dns_target='example.test')
        checks = self.by_id(settings)
        for name in ('smart', 'services_systemd', 'ping', 'dns'):
            self.assertEqual(checks[name]['status'], 'disabled', name)
        diagnostics.shutil.which.assert_not_called()

    def test_missing_tools_are_distinct_from_missing_configuration(self):
        settings = Settings(command_reads=True, smart_devices=('/dev/example',),
                            services=({'systemd': 'example'}, {'docker': 'example'}),
                            ping_target='example.test', dns_target='example.test')
        checks = self.by_id(settings)
        for name in ('smart', 'services_systemd', 'services_docker', 'btrfs', 'ping', 'dns'):
            self.assertEqual(checks[name]['status'], 'missing_tool', name)

    def test_ready_does_not_claim_reading_or_health(self):
        settings = Settings(command_reads=True, mdraid_reads=True, smart_devices=('/dev/example',))
        source = types.SimpleNamespace(st_mode=stat.S_IFREG | 0o444, st_size=20)
        with patch.object(diagnostics.shutil, 'which', return_value='/example/tool'), \
             patch.object(diagnostics.os, 'stat', return_value=source), \
             patch.object(diagnostics.os, 'access', return_value=True):
            checks = self.by_id(settings)
        for name in ('smart', 'mdraid', 'cpu_temperature', 'btrfs'):
            self.assertEqual(checks[name]['status'], 'ready', name)
            self.assertEqual(checks[name]['message'], diagnostics.READY_MESSAGE)

    def test_metadata_failures_are_classified_without_error_details(self):
        for error, status in [(PermissionError('private-path'), 'permission_denied'),
                              (FileNotFoundError('private-path'), 'missing_source'),
                              (OSError('private-path'), 'source_unavailable')]:
            with patch.object(diagnostics.os, 'stat', side_effect=error):
                checks = self.by_id(Settings(storage_mount='/private-path'))
            self.assertEqual(checks['storage']['status'], status)
            self.assertNotIn('private-path', json.dumps(checks))

    def test_private_values_do_not_appear_in_report(self):
        settings = Settings(command_reads=True, mdraid_reads=True,
                            storage_mount='/private-storage', snapshot_dir='/private-snapshot',
                            state_dir=pathlib.Path('/private-state'), smart_devices=('/dev/private-disk',),
                            services=({'name': 'private-service', 'systemd': 'private-unit'},),
                            ping_target='private-ping', dns_target='private-dns', access_token='private-token')
        text = json.dumps(diagnostics.get_diagnostics(settings))
        for private in ('private-storage', 'private-snapshot', 'private-state', 'private-disk',
                        'private-service', 'private-unit', 'private-ping', 'private-dns', 'private-token'):
            self.assertNotIn(private, text)

    def test_state_symlinks_nonregular_and_oversized_are_not_ready(self):
        for mode, size in [(stat.S_IFLNK, 10), (stat.S_IFIFO, 0),
                           (stat.S_IFDIR, 10), (stat.S_IFREG, diagnostics.MAX_STATE_BYTES + 1)]:
            with patch.object(diagnostics.os, 'lstat', return_value=types.SimpleNamespace(st_mode=mode, st_size=size)):
                checks = self.by_id(Settings())
            for name in ('fan_profile', 'rear_fans', 'led_state'):
                self.assertEqual(checks[name]['status'], 'invalid_source')

    def test_access_denied_and_partial_device_failure_are_not_ready(self):
        source = types.SimpleNamespace(st_mode=stat.S_IFREG | 0o444, st_size=20)
        with patch.object(diagnostics.os, 'stat', return_value=source), \
             patch.object(diagnostics.os, 'access', side_effect=lambda path, mode: str(path) != '/dev/private-disk'), \
             patch.object(diagnostics.shutil, 'which', return_value='/example/tool'):
            checks = self.by_id(Settings(command_reads=True, smart_devices=('/dev/good', '/dev/private-disk')))
        self.assertEqual(checks['smart']['status'], 'permission_denied')
        self.assertNotIn('/dev/private-disk', json.dumps(checks))

    def test_failed_fan_discovery_is_not_reported_as_absent_hardware(self):
        with patch.object(diagnostics.glob, 'glob', side_effect=OSError('private-source')):
            checks = self.by_id(Settings())
        self.assertEqual(checks['fan_rpm']['status'], 'source_unavailable')
        self.assertNotIn('private-source', json.dumps(checks))

    def test_cpu_fallback_and_fan_availability_are_only_prerequisites(self):
        source = types.SimpleNamespace(st_mode=stat.S_IFREG | 0o444, st_size=20)
        with patch.object(diagnostics.shutil, 'which', return_value='/example/tool'):
            checks = self.by_id(Settings(command_reads=True))
        self.assertEqual(checks['cpu_temperature']['status'], 'ready')
        with patch.object(diagnostics.glob, 'glob', return_value=['/synthetic/fan']), \
             patch.object(diagnostics.os, 'stat', return_value=source), \
             patch.object(diagnostics.os, 'access', return_value=True):
            checks = self.by_id(Settings())
        self.assertEqual(checks['fan_rpm']['status'], 'ready')
        self.assertIn('reading not tested', checks['fan_rpm']['message'])


if __name__ == '__main__':
    unittest.main()
