"""Loopback-only connection using the user's existing Git credential helper."""
import argparse
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import secrets
import threading
import urllib.parse
import webbrowser

from release_core import GitHub, ReleaseError, ReleaseService

PAGES_URL = 'https://peter-rd-xu.github.io/release-assistant/'


class HelperServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, site, service):
        super().__init__(address, Handler)
        self.site = Path(site).resolve()
        self.service = service
        self.session = secrets.token_urlsafe(32)
        self.operation_lock = threading.Lock()
        self.local_origin = f'http://127.0.0.1:{self.server_port}'
        self.origins = {'https://peter-rd-xu.github.io', self.local_origin}

    def url(self, local=False):
        base = self.local_origin + '/' if local else PAGES_URL
        return base + '#' + urllib.parse.urlencode({'bridge': self.local_origin, 'session': self.session})


class Handler(BaseHTTPRequestHandler):
    server_version = 'ReleaseAssistant'

    def log_message(self, *_args):
        pass

    def allowed_origin(self):
        return self.headers.get('Origin') in self.server.origins

    def trusted_request(self):
        if self.headers.get('Host') != f'127.0.0.1:{self.server.server_port}':
            return False
        origin = self.headers.get('Origin')
        return not origin or origin in self.server.origins

    def send_headers(self, status, content_type='application/json; charset=utf-8', length=None):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        if self.allowed_origin():
            self.send_header('Access-Control-Allow-Origin', self.headers['Origin'])
            self.send_header('Vary', 'Origin')
        if length is not None:
            self.send_header('Content-Length', str(length))

    def json_response(self, status, value):
        data = json.dumps(value, ensure_ascii=False).encode()
        self.send_headers(status, length=len(data))
        self.end_headers()
        self.wfile.write(data)

    def authorized(self):
        return self.trusted_request() and hmac.compare_digest(self.headers.get('X-Release-Session', ''), self.server.session)

    def do_OPTIONS(self):
        if not self.trusted_request() or not self.allowed_origin() or not self.path.startswith('/api/'):
            self.json_response(403, {'error': 'Origin not allowed.'})
            return
        self.send_headers(204)
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type, X-Release-Session')
        self.send_header('Access-Control-Allow-Private-Network', 'true')
        self.end_headers()

    def do_GET(self):
        if not self.trusted_request():
            self.json_response(403, {'error': 'Host or origin not allowed.'})
            return
        url = urllib.parse.urlsplit(self.path)
        if url.path.startswith('/api/'):
            if not self.authorized():
                self.json_response(401, {'error': 'Connection expired. Reopen the link shown by the local helper.'})
                return
            try:
                with self.server.operation_lock:
                    if url.path == '/api/session':
                        result = self.server.service.login()
                    elif url.path == '/api/context':
                        query = urllib.parse.parse_qs(url.query)
                        result, _ = self.server.service.context(query.get('model', [''])[0], query.get('version', [''])[0])
                    else:
                        self.json_response(404, {'error': 'Unknown API route.'})
                        return
                self.json_response(200, result)
            except ReleaseError as error:
                self.json_response(400, {'error': str(error)})
            except Exception:
                self.json_response(500, {'error': 'Unexpected error. Refresh GitHub state before retrying.'})
            return
        # Serve only the three reviewed frontend assets; never arbitrary local files.
        assets = {'/': 'index.html', '/index.html': 'index.html', '/app.js': 'app.js', '/style.css': 'style.css'}
        if url.path not in assets:
            self.json_response(404, {'error': 'Not found.'})
            return
        file = self.server.site / assets[url.path]
        if not file.is_file():
            self.json_response(404, {'error': 'Frontend files are missing. Extract the complete helper download.'})
            return
        data = file.read_bytes()
        self.send_headers(200, (mimetypes.guess_type(file.name)[0] or 'application/octet-stream') + '; charset=utf-8', len(data))
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self' http://127.0.0.1:*; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if not self.authorized():
            self.json_response(401, {'error': 'Invalid connection session or origin.'})
            return
        if self.headers.get_content_type() != 'application/json':
            self.json_response(415, {'error': 'JSON required.'})
            return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 128000:
                raise ReleaseError('Request is empty or too large.')
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ReleaseError('JSON object required.')
            # Serialize preview and mutation operations so one helper cannot race its own reviews.
            with self.server.operation_lock:
                service = self.server.service
                if self.path == '/api/preview':
                    result = service.preview(payload.get('table', ''), payload.get('model'), payload.get('version'))
                elif self.path == '/api/publish-engineering':
                    result = service.publish_engineering(payload.get('reviewId'), payload.get('confirmedTag'), payload.get('allowUnchanged', False))
                elif self.path == '/api/preview-final':
                    result = service.preview_final(payload.get('model'), payload.get('version'))
                elif self.path == '/api/publish-final':
                    result = service.publish_final(payload.get('reviewId'), payload.get('acceptedTag'),
                        payload.get('vehicleValidated'), payload.get('confirmCleanup'))
                elif self.path == '/api/open-pr':
                    pr = service.ensure_pr(payload.get('model'), payload.get('version'))
                    result = {'prUrl': pr['html_url']}
                elif self.path == '/api/disconnect':
                    self.json_response(200, {'disconnected': True})
                    self.server.session = secrets.token_urlsafe(32)
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
                    return
                else:
                    self.json_response(404, {'error': 'Unknown API route.'})
                    return
            self.json_response(200, result)
        except (ReleaseError, ValueError, UnicodeError) as error:
            self.json_response(400, {'error': str(error)})
        except Exception:
            self.json_response(500, {'error': 'Unexpected error. Read GitHub state before retrying; some steps may already have completed.'})


def main():
    parser = argparse.ArgumentParser(description='Connect Release Assistant to your saved GitHub login.')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--local', action='store_true', help='Open the same interface on localhost.')
    parser.add_argument('--pages', action='store_true', help='Open GitHub Pages instead of the default local interface.')
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--read-only', action='store_true', help='Verify reads and previews without permitting any GitHub writes.')
    parser.add_argument('--settings', type=Path, help='Private local repository and component settings JSON.')
    args = parser.parse_args()
    folder = Path(__file__).resolve().parent
    settings_file = args.settings or folder / 'local-settings.json'
    if not settings_file.is_file():
        if args.no_browser:
            raise SystemExit('Select your private settings file with --settings PATH.')
        try:
            import tkinter
            from tkinter import filedialog
            dialog = tkinter.Tk()
            dialog.withdraw()
            selected = filedialog.askopenfilename(title='Select your private Release Assistant settings', filetypes=[('JSON settings', '*.json')])
            dialog.destroy()
        except Exception:
            raise SystemExit('Run with --settings PATH to your private settings JSON.') from None
        if not selected:
            raise SystemExit('No settings selected. No connection was started.')
        settings_file = Path(selected)
    try:
        settings = json.loads(settings_file.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        raise SystemExit('Cannot read the selected settings JSON.') from None
    site = folder / 'site'
    if not site.is_dir():
        site = folder.parent / 'web'
    try:
        server = HelperServer(('127.0.0.1', args.port), site, ReleaseService(GitHub(settings['repository'], read_only=args.read_only), settings))
    except OSError:
        raise SystemExit('Port is in use. Close the previous helper or run with --port 8766.') from None
    print('Release Assistant connection is running. Keep this window open.', flush=True)
    print('GitHub credentials stay on this computer. No release is performed on startup.', flush=True)
    use_local = args.local or not args.pages
    print('Open this connection link in your browser:\n' + server.url(use_local), flush=True)
    print('Local interface (same features):\n' + server.url(True), flush=True)
    print('Hosted interface (optional):\n' + server.url(False), flush=True)
    print('Press Ctrl+C to disconnect.', flush=True)
    if not args.no_browser:
        webbrowser.open(server.url(use_local))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
