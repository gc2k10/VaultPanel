"""Privacy-safe prerequisite checks. No telemetry commands or probes are run.

A ready prerequisite is not a successful measurement or a hardware-health verdict.
The report deliberately omits configured values and operating-system error text.
"""
from __future__ import annotations

import glob
import os
import shutil
import stat
from pathlib import Path

from telemetry import MAX_STATE_BYTES

READY_MESSAGE = 'Prerequisites available; reading not tested.'


def _check(identifier, label, status, message, next_step):
    return {'id': identifier, 'label': label, 'status': status,
            'message': message, 'next_step': next_step}


def _source_status(path, *, directory=False, regular=False, no_follow=False,
                   max_bytes=None):
    """Inspect metadata and access only; never open a device or consume a file."""
    try:
        metadata = os.lstat(path) if no_follow else os.stat(path)
        if directory and not stat.S_ISDIR(metadata.st_mode):
            return 'invalid_source'
        if regular and not stat.S_ISREG(metadata.st_mode):
            return 'invalid_source'
        if max_bytes is not None and metadata.st_size > max_bytes:
            return 'invalid_source'
        mode = os.R_OK | (os.X_OK if directory else 0)
        if not os.access(path, mode):
            return 'permission_denied'
    except (FileNotFoundError, NotADirectoryError):
        return 'missing_source'
    except PermissionError:
        return 'permission_denied'
    except (OSError, ValueError):
        return 'source_unavailable'
    return 'ready'


def _file_check(identifier, label, path, next_step, **options):
    status = _source_status(path, **options)
    messages = {
        'ready': READY_MESSAGE,
        'missing_source': 'The configured or system source is absent.',
        'permission_denied': 'The application account cannot access this source.',
        'invalid_source': 'The source has an unsupported type or exceeds the size limit.',
        'source_unavailable': 'Source metadata could not be checked.',
    }
    return _check(identifier, label, status, messages[status], next_step)


def _command_check(identifier, label, settings, tool, next_step, *, configured=True):
    if not configured:
        return _check(identifier, label, 'not_configured',
                      'No source is configured for this optional reading.', next_step)
    if not settings.command_reads:
        return _check(identifier, label, 'disabled',
                      'Optional command reads are disabled.',
                      'Review command_reads in the local configuration. Enable it only if you want these read-only checks.')
    try:
        available = bool(shutil.which(tool))
    except (OSError, ValueError):
        available = False
    if not available:
        return _check(identifier, label, 'missing_tool',
                      f'The {tool} executable is unavailable to the application.', next_step)
    return _check(identifier, label, 'ready', READY_MESSAGE,
                  'Check the latest read results below; tool availability does not prove access or valid output.')


def get_diagnostics(settings):
    """Return a shareable prerequisite report without configuration values.

    Only metadata, executable discovery and access checks are used. No content is
    read, no command is executed and no network probe is made. The enabled live
    collectors can report their actual read failures separately.
    """
    checks = []
    checks.append(_file_check(
        'storage', 'Storage capacity', settings.storage_mount,
        'Set storage_mount to the existing filesystem directory you want to monitor. Check read access for the application account.',
        directory=True))

    if settings.snapshot_dir:
        checks.append(_file_check(
            'snapshots', 'Snapshot listing', settings.snapshot_dir,
            'Check snapshot_dir and directory access for the application account. A snapshot listing does not validate backups.',
            directory=True))
    else:
        checks.append(_check('snapshots', 'Snapshot listing', 'not_configured',
                             'No snapshot directory is configured.',
                             'Set snapshot_dir only if you want to list existing snapshots. Backup operations remain disabled.'))

    checks.append(_command_check(
        'smart', 'SMART readings', settings, 'smartctl',
        'Configure smart_devices using existing device paths and check that smartctl is available to the application account.',
        configured=bool(settings.smart_devices)))
    if checks[-1]['status'] == 'ready':
        statuses = [_source_status(device) for device in settings.smart_devices]
        for status in ('permission_denied', 'missing_source', 'invalid_source', 'source_unavailable'):
            if status in statuses:
                checks[-1] = _check('smart', 'SMART readings', status,
                                    'At least one configured device cannot be accessed by the application.',
                                    'Review smart_devices and narrowly scoped read permissions. Tool presence alone does not establish device access.')
                break

    for backend, label, tool in [('systemd', 'System services', 'systemctl'),
                                 ('docker', 'Container services', 'docker')]:
        checks.append(_command_check(
            f'services_{backend}', label, settings, tool,
            f'Configure a service with the {backend} backend and check that {tool} is available. The backend must already be managed separately.',
            configured=any(backend in service for service in settings.services)))

    checks.append(_command_check(
        'btrfs', 'BTRFS status', settings, 'btrfs',
        'Use this check only for a BTRFS filesystem. Check the btrfs executable and storage_mount; other filesystems do not provide BTRFS readings.'))

    if not settings.mdraid_reads:
        checks.append(_check('mdraid', 'Linux software RAID', 'disabled',
                             'Optional kernel RAID reads are disabled.',
                             'Enable mdraid_reads only for Linux software RAID. This setting is independent of command_reads and does not control the array.'))
    else:
        checks.append(_file_check(
            'mdraid', 'Linux software RAID', '/proc/mdstat',
            'This reading requires Linux kernel software RAID status. An absent array is not evidence of a healthy or failed array.',
            regular=True))

    cpu_source = _file_check('cpu_temperature', 'CPU temperature',
                             '/sys/class/thermal/thermal_zone0/temp',
                             'A supported Linux thermal source or Raspberry Pi vcgencmd read is required.',
                             regular=True)
    if cpu_source['status'] != 'ready' and settings.command_reads:
        command = _command_check('cpu_temperature', 'CPU temperature', settings,
                                  'vcgencmd',
                                  'No usable thermal source was found. A supported Linux thermal source or Raspberry Pi vcgencmd read is required.')
        if command['status'] == 'ready':
            cpu_source = command
    checks.append(cpu_source)

    fan_discovery_failed = False
    try:
        fan_paths = glob.glob('/sys/class/hwmon/hwmon*/fan*_input')
    except OSError:
        fan_paths = []
        fan_discovery_failed = True
    fan_statuses = [_source_status(path, regular=True) for path in fan_paths]
    if 'ready' in fan_statuses:
        checks.append(_check('fan_rpm', 'Fan RPM', 'ready', READY_MESSAGE,
                             'Only fans exported by the operating system can report RPM. Case fans may not expose a tachometer.'))
    elif fan_statuses:
        checks.append(_check('fan_rpm', 'Fan RPM', fan_statuses[0],
                             'A fan source was found but its prerequisites are unavailable.',
                             'Check read access to the system fan source. VaultPanel does not install drivers or change fans.'))
    elif fan_discovery_failed:
        checks.append(_check('fan_rpm', 'Fan RPM', 'source_unavailable',
                             'System fan sources could not be checked.',
                             'Check access to system sensor metadata. No fan health result can be inferred.'))
    else:
        checks.append(_check('fan_rpm', 'Fan RPM', 'missing_source',
                             'No system fan RPM source was found.',
                             'The hardware and driver must expose fan RPM. Some case fans do not; this alone does not mean a fan has failed.'))

    for identifier, label, filename in [('fan_profile', 'Fan profile state', 'fans.json'),
                                        ('rear_fans', 'Rear fan state', 'fan-control.state'),
                                        ('led_state', 'LED state', 'led.json')]:
        checks.append(_file_check(
            identifier, label, Path(settings.state_dir) / filename,
            'Check state_dir and the existing state provider. VaultPanel only reads regular state files; it does not create them or control hardware.',
            regular=True, no_follow=True, max_bytes=MAX_STATE_BYTES))

    for identifier, label, tool, configured in [
            ('ping', 'Connectivity probe', 'ping', bool(settings.ping_target)),
            ('dns', 'DNS probe', 'getent', bool(settings.dns_target))]:
        checks.append(_command_check(
            identifier, label, settings, tool,
            f'Set {identifier}_target only if you want an explicit network probe and check that {tool} is available. No probe is made by this diagnostic check.',
            configured=configured))

    return {'kind': 'preflight', 'read_only': True, 'checks': checks}
