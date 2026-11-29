"""Portable configuration; validation never probes hardware or writes files."""
from __future__ import annotations

import json
import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path

MAX_CONFIG_BYTES = 65536
FILE_KEYS = frozenset({
    'storage_mount', 'snapshot_dir', 'state_dir', 'smart_devices', 'services',
    'mdraid_reads', 'command_reads', 'ping_target', 'dns_target',
})


class ConfigurationError(ValueError):
    """A validation message with no user-supplied values or private paths."""


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ConfigurationError('Configuration contains duplicate JSON keys')
        result[key] = value
    return result


def _json(value, label):
    try:
        return json.loads(value, object_pairs_hook=_unique_object)
    except ConfigurationError:
        raise
    except (ValueError, TypeError, RecursionError):
        raise ConfigurationError(f'{label} must contain valid JSON') from None


def _load_file(filename):
    """Read one explicit regular file, without following its final symlink."""
    descriptor = None
    try:
        descriptor = os.open(filename, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > MAX_CONFIG_BYTES:
            raise ConfigurationError('VAULTPANEL_CONFIG must be a regular file of at most 64 KiB')
        with os.fdopen(descriptor, 'rb') as stream:
            descriptor = None
            data = stream.read(MAX_CONFIG_BYTES + 1)
        if len(data) > MAX_CONFIG_BYTES:
            raise ConfigurationError('VAULTPANEL_CONFIG exceeds the 64 KiB limit')
        content = _json(data.decode('utf-8'), 'VAULTPANEL_CONFIG')
    except ConfigurationError:
        raise
    except (OSError, UnicodeError, ValueError):
        raise ConfigurationError('VAULTPANEL_CONFIG could not be read as a regular UTF-8 file') from None
    finally:
        if descriptor is not None:
            os.close(descriptor)
    if not isinstance(content, dict):
        raise ConfigurationError('VAULTPANEL_CONFIG must contain a JSON object')
    if 'access_token' in content or 'VAULTPANEL_ACCESS_TOKEN' in content:
        raise ConfigurationError('Access tokens belong only in VAULTPANEL_ACCESS_TOKEN, not the JSON file')
    if content.keys() - FILE_KEYS:
        raise ConfigurationError('VAULTPANEL_CONFIG contains unsupported keys; see config.example.json')
    return content


def _text(value, label, *, allow_empty=True, limit=4096):
    if not isinstance(value, str) or '\x00' in value or len(value) > limit or (not allow_empty and not value):
        raise ConfigurationError(f'{label} must be a valid text value')
    return value


def _boolean(value, label):
    if type(value) is not bool:
        raise ConfigurationError(f'{label} must be true or false')
    return value


def _services(value):
    if not isinstance(value, list) or len(value) > 64:
        raise ConfigurationError('services must be a JSON list of at most 64 entries')
    result = []
    for service in value:
        if not isinstance(service, dict) or service.keys() - {'name', 'systemd', 'docker', 'port', 'description'}:
            raise ConfigurationError('Each service must contain only documented service fields')
        clean = dict(service)
        _text(clean.get('name'), 'Service name', allow_empty=False, limit=128)
        backends = [key for key in ('systemd', 'docker') if key in clean]
        if len(backends) != 1 or not isinstance(clean[backends[0]], str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.@-]{0,127}', clean[backends[0]]):
            raise ConfigurationError('Service requires exactly one valid backend identifier')
        if clean.get('port') is not None and (type(clean['port']) is not int or not 1 <= clean['port'] <= 65535):
            raise ConfigurationError('Service port must be an integer between 1 and 65535')
        if 'description' in clean:
            _text(clean['description'], 'Service description', limit=512)
        clean.setdefault('port', None)
        clean['panel'] = None
        result.append(clean)
    return tuple(result)


@dataclass(frozen=True)
class Settings:
    storage_mount: str = '/'
    snapshot_dir: str = ''
    state_dir: Path = Path('state')
    smart_devices: tuple = ()
    services: tuple = ()
    mdraid_reads: bool = False
    command_reads: bool = False
    ping_target: str = ''
    dns_target: str = ''
    access_token: str = field(default='', repr=False)

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        filename = _text(env.get('VAULTPANEL_CONFIG', ''), 'VAULTPANEL_CONFIG')
        values = _load_file(filename) if filename else {}
        # Check the profile even when an environment override will replace a field.
        cls._validated(values)
        for key in FILE_KEYS:
            variable = 'VAULTPANEL_' + key.upper()
            if variable not in env:
                continue
            value = _text(env[variable], variable, limit=MAX_CONFIG_BYTES if key == 'services' else 4096)
            if key in {'command_reads', 'mdraid_reads'}:
                if value.lower() not in {'true', 'false'}:
                    raise ConfigurationError(f'{variable} must be true or false')
                value = value.lower() == 'true'
            elif key == 'services':
                value = _json(value, variable)
            elif key == 'smart_devices':
                value = list(filter(None, value.split(',')))
            values[key] = value
        values['access_token'] = _text(env.get('VAULTPANEL_ACCESS_TOKEN', ''), 'VAULTPANEL_ACCESS_TOKEN')
        return cls._validated(values)

    @classmethod
    def _validated(cls, values):
        storage = _text(values.get('storage_mount', '/'), 'storage_mount', allow_empty=False)
        snapshots = _text(values.get('snapshot_dir', ''), 'snapshot_dir')
        state = _text(values.get('state_dir', 'state'), 'state_dir', allow_empty=False)
        if not storage.startswith('/') or (snapshots and not snapshots.startswith('/')):
            raise ConfigurationError('storage_mount and nonempty snapshot_dir must be absolute paths')
        devices = values.get('smart_devices', [])
        if not isinstance(devices, list) or len(devices) > 32 or any(not isinstance(device, str) or not re.fullmatch(r'/dev/[a-zA-Z0-9_-]{1,128}', device) for device in devices):
            raise ConfigurationError('smart_devices must be a list of at most 32 valid /dev/ device paths')
        targets = [_text(values.get(key, ''), key, limit=253) for key in ('ping_target', 'dns_target')]
        if any(target and not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9.:-]*', target) for target in targets):
            raise ConfigurationError('ping_target and dns_target must be hostnames or addresses, not URLs')
        return cls(storage_mount=storage, snapshot_dir=snapshots, state_dir=Path(state),
                   smart_devices=tuple(devices), services=_services(values.get('services', [])),
                   mdraid_reads=_boolean(values.get('mdraid_reads', False), 'mdraid_reads'),
                   command_reads=_boolean(values.get('command_reads', False), 'command_reads'),
                   ping_target=targets[0], dns_target=targets[1],
                   access_token=values.get('access_token', ''))


settings = Settings.from_env()
