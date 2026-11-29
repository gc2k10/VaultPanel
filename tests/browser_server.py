"""Local synthetic fixture server: no collectors, hardware calls or host data."""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import app
from app import create_app
import collectors
from read_observations import record

fixture = json.loads((pathlib.Path(__file__).parent / 'browser' / 'telemetry.json').read_text())
app.get_diagnostics = lambda settings: fixture['diagnostics']
for name in ('overview', 'cooling', 'storage', 'services', 'network', 'alerts'):
    def synthetic_read(name=name):
        for issue in fixture[name].get('_diagnostics', []):
            record(issue['id'], issue['status'])
        return fixture[name]
    setattr(collectors, 'get_' + name, synthetic_read)

if __name__ == '__main__':
    create_app({'ACCESS_TOKEN': ''}).run(host='127.0.0.1', port=8091, debug=False)
