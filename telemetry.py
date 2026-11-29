"""Bounded, regular-file-only reads for optional local state."""
import json
import os
import re
import stat
from read_observations import record, record_exception

MAX_STATE_BYTES = 4096


def read_text(path, *, source='state_file'):
    descriptor = None
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > MAX_STATE_BYTES:
            record(source, 'invalid_output')
            return ''
        with os.fdopen(descriptor, 'rb') as stream:
            descriptor = None
            data = stream.read(MAX_STATE_BYTES + 1)
        if len(data) > MAX_STATE_BYTES:
            record(source, 'invalid_output')
            return ''
        text = data.decode('utf-8')
        if not text.strip():
            record(source, 'empty_output')
        return text
    except (OSError, UnicodeError) as error:
        record_exception(source, error)
        return ''
    finally:
        if descriptor is not None:
            os.close(descriptor)


def read_state(path, *, source='state_file'):
    text = read_text(path, source=source)
    if not text:
        return {}
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        record(source, 'invalid_output')
        return {}
    if not isinstance(data, dict):
        record(source, 'invalid_output')
        return {}
    clean = {}
    choices = {
        'mode': {'STATIC', 'RAINBOW', 'BREATHING', 'PULSE', 'THERMAL', 'NIGHT', 'CUSTOM'},
        'profile': {'AUTO', 'SILENT', 'BALANCED', 'PERFORMANCE', 'MANUAL'},
        'fan_led': {'ON', 'OFF', 'FOLLOW'},
    }
    for key, values in choices.items():
        if isinstance(data.get(key), str) and data[key] in values:
            clean[key] = data[key]
    for key in ('brightness', 'speed'):
        if type(data.get(key)) is int and 0 <= data[key] <= 100:
            clean[key] = data[key]
    if isinstance(data.get('color'), str) and re.fullmatch(r'#[0-9a-fA-F]{6}', data['color']):
        clean['color'] = data['color']
    if isinstance(data.get('scene'), str) and len(data['scene']) <= 64:
        clean['scene'] = data['scene']
    if not clean:
        record(source, 'invalid_output')
    return clean
