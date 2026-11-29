"""Validate configuration without starting the app or reading any telemetry."""
import sys

sys.dont_write_bytecode = True

import argparse
import json
import os
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', help='Explicit local JSON configuration file')
    parser.add_argument('--json', action='store_true', help='Print a redacted machine-readable report')
    args = parser.parse_args()
    if args.config is not None:
        os.environ['VAULTPANEL_CONFIG'] = args.config
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    try:
        from config import settings
    except ValueError as error:
        report = {'valid': False, 'error': str(error)}
        print(json.dumps(report) if args.json else 'Invalid configuration: ' + report['error'])
        return 2
    report = {
        'valid': True,
        'read_only': True,
        'command_reads': settings.command_reads,
        'mdraid_reads': settings.mdraid_reads,
        'smart_device_count': len(settings.smart_devices),
        'service_count': len(settings.services),
        'snapshot_directory_configured': bool(settings.snapshot_dir),
        'ping_target_configured': bool(settings.ping_target),
        'dns_target_configured': bool(settings.dns_target),
        'access_token_configured': bool(settings.access_token),
        'hardware_checked': False,
    }
    if args.json:
        print(json.dumps(report, sort_keys=True))
    else:
        print('Configuration is valid. Hardware and permissions have not been checked.')
        print('Read-only mode: hardware controls and backups remain disabled.')
        print(f"Services: {report['service_count']}; SMART devices: {report['smart_device_count']}.")
        print('Command reads: ' + ('enabled' if settings.command_reads else 'disabled') +
              '; mdraid reads: ' + ('enabled' if settings.mdraid_reads else 'disabled') + '.')
        if not settings.command_reads and (settings.services or settings.smart_devices or settings.ping_target or settings.dns_target):
            print('Configured services, SMART devices and probes remain unread while command reads are disabled.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
