"""Explicit read boundary. No sudo, shell, control driver, or backup execution."""
import subprocess
import os
import selectors
import time
from dataclasses import dataclass
from read_observations import record, record_exception

MAX_OUTPUT_BYTES = 65536


def capture(cmd, timeout):
    """Drain a bounded stdout pipe; discard stderr and reap on every exit."""
    with subprocess.Popen(cmd, shell=False, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as process:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                deadline = time.monotonic() + timeout
                chunks = []
                size = 0
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not selector.select(remaining):
                        raise subprocess.TimeoutExpired(cmd, timeout)
                    chunk = os.read(process.stdout.fileno(), min(8192, MAX_OUTPUT_BYTES + 1 - size))
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > MAX_OUTPUT_BYTES:
                        raise ValueError('Diagnostic output exceeded limit')
                    chunks.append(chunk)
                code = process.wait(timeout=max(0.001, deadline - time.monotonic()))
                return code, b''.join(chunks).decode('utf-8')
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()


def disabled_operation(operation):
    return {'ok': False, 'error': 'Hardware writes and backups are disabled in this review build',
            'operation': operation}


def permitted_read(cmd):
    if not isinstance(cmd, list) or not cmd or not all(isinstance(v, str) for v in cmd):
        return False
    exact = [
        ['vcgencmd', 'measure_temp'], ['hostname', '-I'], ['tailscale', 'ip', '-4'],
        ['ip', 'route'], ['lsblk', '-J', '-o', 'NAME,SIZE,TYPE,MOUNTPOINT,MODEL'],
        ['docker', 'ps', '--format', '{{.Names}}'],
    ]
    if cmd in exact:
        return True
    if len(cmd) == 3 and cmd[0] == 'systemctl' and cmd[1] in {'is-active', 'is-enabled'}:
        return not cmd[2].startswith('-')
    if len(cmd) == 6 and cmd[:2] == ['systemctl', 'show'] and cmd[3:] == ['-p', 'ActiveEnterTimestamp', '--value']:
        return not cmd[2].startswith('-')
    if len(cmd) == 3 and cmd[:2] == ['smartctl', '-a']:
        return cmd[2].startswith('/dev/')
    if len(cmd) == 4 and cmd[:3] in [['btrfs', 'scrub', 'status'], ['btrfs', 'filesystem', 'show']]:
        return cmd[3].startswith('/')
    if len(cmd) == 5 and cmd[:4] == ['docker', 'inspect', '-f', '{{.State.StartedAt}}']:
        return not cmd[4].startswith('-')
    if len(cmd) == 6 and cmd[:5] == ['ping', '-c', '1', '-W', '1']:
        return bool(cmd[-1]) and not cmd[-1].startswith('-')
    if len(cmd) == 3 and cmd[:2] == ['getent', 'hosts']:
        return bool(cmd[-1]) and not cmd[-1].startswith('-')
    return False


def command_source(cmd):
    if not isinstance(cmd, list) or not cmd or not isinstance(cmd[0], str):
        return 'telemetry'
    return {'vcgencmd': 'cpu_temperature_command', 'hostname': 'lan_address',
            'tailscale': 'tailscale', 'ip': 'routes', 'lsblk': 'block_devices',
            'docker': 'docker', 'systemctl': 'systemd', 'smartctl': 'smart',
            'btrfs': 'btrfs', 'ping': 'ping', 'getent': 'dns'}.get(cmd[0], 'telemetry')


@dataclass(frozen=True)
class ReadResult:
    output: str = ''
    status: str = 'read_failed'
    exit_code: int | None = None


def read_command_result(cmd, timeout=3, *, enabled=False):
    """Keep execution failure distinct from a valid negative probe response."""
    source = command_source(cmd)
    if not enabled:
        record(source, 'disabled')
        return ReadResult(status='disabled')
    if not permitted_read(cmd):
        record(source, 'rejected')
        return ReadResult(status='rejected')
    try:
        code, output = capture(cmd, timeout)
        output = output.strip()
        if cmd[:2] == ['systemctl', 'is-active'] and code in {3, 4} and output in {'inactive', 'failed', 'unknown'}:
            return ReadResult(output, 'available', code)
        if cmd[:2] == ['systemctl', 'is-enabled'] and code == 1 and output in {'disabled', 'masked'}:
            return ReadResult(output, 'available', code)
        # smartctl's health bits can be nonzero while stdout contains valid findings.
        if code and (cmd[0] != 'smartctl' or code & 3):
            if (cmd[0] == 'ping' and code == 1) or (cmd[0] == 'getent' and code == 2):
                record(source, 'probe_no_response')
            else:
                record(source, 'command_failed')
            return ReadResult(status='command_failed', exit_code=code)
        # An empty running-container list is a valid result, not missing telemetry.
        if not output and cmd != ['docker', 'ps', '--format', '{{.Names}}']:
            record(source, 'empty_output')
        return ReadResult(output, 'available', code)
    except subprocess.TimeoutExpired:
        record(source, 'timeout')
        return ReadResult(status='timeout')
    except (OSError, ValueError) as error:
        record_exception(source, error, command=True)
        return ReadResult(status='read_failed')


def read_command(cmd, timeout=3, *, enabled=False):
    return read_command_result(cmd, timeout, enabled=enabled).output


def read_mdstat(*, enabled=False):
    """Read only the fixed kernel status file, with an explicit independent opt-in."""
    if not enabled:
        record('mdraid', 'disabled')
        return ''
    from mdraid import MAX_MDSTAT_BYTES
    try:
        with open('/proc/mdstat', 'rb') as source:
            data = source.read(MAX_MDSTAT_BYTES + 1)
        if len(data) > MAX_MDSTAT_BYTES:
            record('mdraid', 'invalid_output')
            return ''
        text = data.decode('utf-8')
        if not text.strip():
            record('mdraid', 'empty_output')
        return text
    except (OSError, UnicodeError) as error:
        record_exception('mdraid', error)
        return ''
