"""Read-only review application; importing it never starts a server."""
import hmac
from datetime import datetime, timezone
from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import HTTPException
from config import settings
import collectors
from hardware import disabled_operation
from diagnostics import get_diagnostics
from read_observations import collect_observations


def create_app(config=None):
    app = Flask(__name__)
    app.config.update(TRUSTED_HOSTS=['localhost', '127.0.0.1', '[::1]'],
                      MAX_CONTENT_LENGTH=4096, ACCESS_TOKEN=settings.access_token)
    if config:
        app.config.update(config)

    @app.errorhandler(Exception)
    def unavailable(error):
        if isinstance(error, HTTPException):
            return error
        # Do not expose exception text, local paths, or upstream output.
        if request.path.startswith('/api/'):
            return jsonify(ok=False, error='Telemetry unavailable'), 503
        return jsonify(ok=False, error='Page unavailable'), 500

    @app.before_request
    def guard():
        # No proxy header trust. Local-only even when another WSGI server is used.
        if request.remote_addr not in {'127.0.0.1', '::1'}:
            return jsonify(ok=False, error='Local access only'), 403
        token = app.config['ACCESS_TOKEN']
        if token:
            auth = request.authorization
            supplied = auth.password if auth and auth.type == 'basic' else ''
            if not supplied or not hmac.compare_digest(supplied.encode(), token.encode()):
                return ('Authentication required', 401,
                        {'WWW-Authenticate': 'Basic realm="VaultPanel", charset="UTF-8"'})

    @app.after_request
    def headers(response):
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"
        return response

    @app.get('/')
    @app.get('/retro')
    def retro():
        return render_template('index_retro.html', title='VaultPanel Retro')

    for name in ('overview', 'cooling', 'storage', 'services', 'network'):
        def read(name=name):
            with collect_observations() as observations:
                payload = getattr(collectors, 'get_' + name)()
            return jsonify({**payload, '_diagnostics': observations})
        app.add_url_rule('/api/' + name, name, read, methods=['GET'])

    @app.get('/api/alerts')
    def alerts():
        with collect_observations() as observations:
            payload = collectors.get_alerts()
        return jsonify(alerts=payload['alerts'], history=[],
                       _diagnostics=observations,
                       generated_at=datetime.now(timezone.utc).isoformat())

    @app.get('/api/diagnostics')
    def diagnostics():
        # Prerequisite checks do not execute commands or perform network probes.
        return jsonify(get_diagnostics(settings))

    @app.get('/api/system')
    def system():
        # The old endpoint executed a deployment-specific shell script.
        with collect_observations() as observations:
            payload = collectors.get_overview()
        return jsonify({**payload, '_diagnostics': observations})

    @app.get('/api/capabilities')
    def capabilities():
        return jsonify(read_only=True, hardware_writes=False, backups=False,
                       command_reads=settings.command_reads)

    for name in ('backup', 'led', 'fans', 'oled'):
        def disabled(name=name):
            return jsonify(disabled_operation(name)), 403
        app.add_url_rule('/api/' + name, name, disabled, methods=['POST'])
    return app


app = create_app()

if __name__ == '__main__':
    app.run(host='127.0.0.1', port=8090, debug=False)
