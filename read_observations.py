"""Request-local, redacted observations from existing read-only collectors."""
from contextlib import contextmanager
from contextvars import ContextVar

_observations = ContextVar('vaultpanel_read_observations', default=None)

# Only these constants enter a diagnostic response; never interpolate arguments,
# exception text, output, paths, hostnames, or configured service identifiers.
SOURCES = {
    'telemetry': 'Telemetry', 'cpu_temperature': 'CPU temperature file',
    'cpu_temperature_command': 'CPU temperature command',
    'cpu_usage': 'CPU usage', 'memory': 'Memory', 'uptime': 'Uptime',
    'load_average': 'Load average', 'storage': 'Storage capacity',
    'snapshots': 'Snapshot listing', 'smart': 'SMART readings',
    'smart_temperature': 'SMART temperature', 'smart_health': 'SMART health',
    'btrfs': 'BTRFS status', 'block_devices': 'Block devices',
    'mdraid': 'Linux MD RAID', 'services': 'Configured services',
    'systemd': 'Systemd services', 'docker': 'Docker services',
    'lan_address': 'LAN address', 'tailscale': 'Tailscale address',
    'routes': 'Network route', 'ping': 'Connectivity probe', 'dns': 'DNS probe',
    'fans': 'Fan speed', 'led_state': 'LED state', 'fan_state': 'Fan profile',
    'rear_fan_state': 'Rear fan state', 'state_file': 'Optional state file',
}
STATUSES = {
    'disabled': ('This optional read is disabled.', 'Enable the matching read setting only if you need this source.'),
    'not_configured': ('No source is configured for this reading.', 'Add this optional source to your private configuration if needed.'),
    'rejected': ('The read is outside the allowed boundary.', 'Use a supported read-only source; no command was executed.'),
    'missing_tool': ('The required local command could not be found.', 'Check whether the optional tool is installed and available to the application.'),
    'missing_source': ('The source is not present on this host.', 'Check the configured source; hardware-specific readings may be unavailable on this host.'),
    'permission_denied': ('The operating system denied this read.', 'Review access to this specific source. Do not run the whole panel with elevated privileges.'),
    'timeout': ('The read exceeded its time limit.', 'Check the source responsiveness and retry; the panel stopped waiting.'),
    'invalid_output': ('The source did not provide a supported reading.', 'Check source compatibility and format. No healthy state was inferred.'),
    'unverified': ('The available reading does not establish health.', 'Check source support and completion state. No healthy state was inferred.'),
    'command_failed': ('The command failed; the cause was not disclosed.', 'Check the optional tool locally. This result alone does not prove a permission or hardware fault.'),
    'empty_output': ('The source returned no reading.', 'Check that this source exposes the requested data.'),
    'read_failed': ('The source could not be read.', 'Check the local source and retry; private error details are not exposed.'),
    'probe_no_response': ('The configured probe returned no successful response.', 'Check the configured target. This does not establish that the entire network is offline.'),
}


@contextmanager
def collect_observations():
    """Collect only this request's observations, including nested scopes safely."""
    observations = []
    token = _observations.set(observations)
    try:
        yield observations
    finally:
        _observations.reset(token)


def record(source_id, status):
    observations = _observations.get()
    if observations is None:
        return
    source_id = source_id if source_id in SOURCES else 'telemetry'
    status = status if status in STATUSES else 'read_failed'
    if any(item['id'] == source_id and item['status'] == status for item in observations):
        return
    message, next_step = STATUSES[status]
    observations.append({'id': source_id, 'label': SOURCES[source_id],
                         'status': status, 'message': message, 'next_step': next_step})


def record_exception(source_id, error, *, command=False):
    if isinstance(error, FileNotFoundError):
        status = 'missing_tool' if command else 'missing_source'
    elif isinstance(error, PermissionError):
        status = 'permission_denied'
    elif isinstance(error, (ValueError, UnicodeError)):
        status = 'invalid_output'
    else:
        status = 'read_failed'
    record(source_id, status)
