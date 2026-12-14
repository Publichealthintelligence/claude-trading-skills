"""Railway transport for the unchanged original PR 2 Watchlist."""
import json
import logging
import os
import sys
import threading
from datetime import date
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

SOURCE = Path(__file__).resolve().parent.with_name('weekly-reversal-pr2')
sys.path.insert(0, str(SOURCE))
import app as original
import feeds

REVISION = '5ca816f3a92683a86e7b6a3ca9b7c15b5c433c51'
UNIVERSE_SOURCE = 'Original PR 2 Stock Groups snapshot (6 December 2026)'

def stock_groups():
    return feeds.csv_values(original.TEMPLATE.read_text(encoding='utf-8-sig'))

class HostedWatchlist(original.Dashboard):
    state = {'running': False}
    lock = threading.Lock()

    def local_host(self):
        hosts = {f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'}
        public = os.environ.get('RAILWAY_PUBLIC_DOMAIN')
        if public:
            hosts.add(public)
        return self.headers.get('Host') in hosts

    def end_headers(self):
        self.send_header('X-Content-Type-Options', 'nosniff')
        super().end_headers()

    def do_GET(self):
        self.path = urlsplit(self.path).path
        if self.path == '/health':
            return self.respond(json.dumps({'status': 'ok', 'original_revision': REVISION,
                'scanner': 'Weekly Reversal Watchlist PR 2'}))
        if not self.local_host():
            return self.respond('{}', status=403)
        if self.path == '/':
            page = original.FILE.read_text(encoding='utf-8')
            page = page.replace('id="sheet" type="file"', 'id="sheet" type="file" disabled')
            page = page.replace('id="candles" type="file"', 'id="candles" type="file" disabled')
            page = page.replace('Optional override for the default ticker list.',
                                'Original public snapshot is fixed on this hosted scanner.')
            page = page.replace('Leave blank to fetch live historical candles.',
                                'Private candle uploads are disabled on this public host.')
            return self.respond(page, 'text/html')
        if self.path == '/status':
            with self.lock:
                state = dict(self.state)
            state['universe_source'] = UNIVERSE_SOURCE
            if 'report' in state:
                state['report'] = {k: v for k, v in state['report'].items() if k != 'rows'}
            return self.respond(json.dumps(state))
        return super().do_GET()

    def do_POST(self):
        if not self.local_host():
            return self.respond('{}', status=403)
        if urlsplit(self.path).path != '/scan':
            return self.respond('{}', status=404)
        host = self.headers.get('Host')
        origin = self.headers.get('Origin')
        scheme = 'https' if host == os.environ.get('RAILWAY_PUBLIC_DOMAIN') else 'http'
        if origin and origin != f'{scheme}://{host}':
            return self.respond('{"error":"Origin does not match this dashboard."}', status=403)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if self.headers.get_content_type() != 'application/json' or not 0 < size <= 16384:
                raise ValueError('Invalid scan request.')
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict) or set(data) - {'as_of'}:
                raise ValueError('Only scan date is accepted by the public scanner.')
            cutoff = date.fromisoformat(data.get('as_of') or original.today()).isoformat()
            if cutoff > original.today():
                raise ValueError('The scan date cannot be in the future.')
        except (ValueError, TypeError, AttributeError) as exc:
            return self.respond(json.dumps({'error': str(exc)}), status=400)
        with self.lock:
            if self.state['running']:
                return self.respond('{"error":"A scan is already running."}', status=409)
            self.state.clear()
            self.state.update(running=True, done=0, total=None)
        threading.Thread(target=self.scan, args=({}, cutoff), daemon=True).start()
        return self.respond('{"running":true}', status=202)

    @classmethod
    def scan(cls, data, as_of):
        def progress(done, total):
            with cls.lock:
                cls.state.update(done=done, total=total)
        try:
            report = original.run(stock_groups(), as_of, progress=progress)
            report['universe_source'] = UNIVERSE_SOURCE
        except Exception:
            logging.exception('PR 2 scan failed')
            with cls.lock:
                cls.state.update(running=False, error='Scan failed. Please retry.')
        else:
            with cls.lock:
                cls.state.update(running=False, report=report)

if __name__ == '__main__':
    port = int(os.environ.get('PORT', '8080'))
    print(f'Original PR 2 {REVISION}; {len(feeds.universe(stock_groups()))} listings; listening on {port}', flush=True)
    with ThreadingHTTPServer(('0.0.0.0', port), HostedWatchlist) as server:
        server.serve_forever()
