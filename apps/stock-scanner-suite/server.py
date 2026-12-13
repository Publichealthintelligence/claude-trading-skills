"""Serve one unified stock scanner through a cross-platform dashboard."""
import argparse
import json
import os
import sys
import threading
from uuid import uuid4
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
for sibling in ('weekly-reversal', 'weekly-breakout-retest'):
    sys.path.insert(0, str(HERE.with_name(sibling)))

import app as weekly_app
import feeds
from market_store import default_store
from functools import lru_cache
import run as retest_app
from unified import live_listing, final_report
from reference_assets import import_reference, import_schematics, SCHEMATICS

NAMES = {'retest': 'Stock Setup Scanner'}
TEMPLATE = retest_app.TEMPLATE


@lru_cache(maxsize=1)
def shared_store():
    return default_store()


@lru_cache(maxsize=128)
def current_market_cutoff(venue, minute):
    try:
        return feeds.exchange_sessions(venue,datetime.now(timezone.utc).date().isoformat(),completed_daily=True)[0]
    except (KeyError,ValueError):
        return None


def settings(mode):
    # Deliberately expose no competing mode or obsolete candle sequence settings.
    return {}


def prepare(mode, body):
    if not isinstance(body, dict) or set(body)-{'as_of','settings'}:
        raise ValueError('Invalid scan request.')
    if body.get('settings', {}) != {}:
        raise ValueError('The scanner has been redesigned. Refresh the page and start a unified scan.')
    cutoff = date.fromisoformat(body.get('as_of') or weekly_app.today()).isoformat()
    if cutoff > weekly_app.today():
        raise ValueError('The scan date cannot be in the future.')
    def work(progress, publish=lambda row: None, cancel_event=None):
        return final_report(retest_app.scan(cutoff, include_wide_base=True,
            include_structure=True, include_demand=True, unified_mode=True, progress=progress,
            market_store=shared_store(), on_result=publish, cancel_event=cancel_event))
    return work


def saved_scan(value=None):
    with shared_store().connect() as db:
        db.execute("CREATE TABLE IF NOT EXISTS saved_scan (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)")
        if value is not None:
            db.execute("INSERT OR REPLACE INTO saved_scan VALUES (1,?)", (json.dumps(value, allow_nan=False),))
            return value
        row = db.execute("SELECT payload FROM saved_scan WHERE id=1").fetchone()
        return json.loads(row[0]) if row else None


class Handler(BaseHTTPRequestHandler):
    cancel = threading.Event()
    saved_available = False

    @classmethod
    def restore(cls):
        saved = saved_scan()
        cls.saved_available = bool(saved)
        if saved:
            saved['live_matches'] = {(r.get('venue'),r.get('code'),r.get('symbol')):r for r in saved['live_matches']}
            saved['evaluated'] = {}
            cls.states['retest'].clear()
            cls.states['retest'].update(saved)
        return bool(saved)

    states = {mode: {'running': False} for mode in NAMES}
    lock = threading.Lock()

    def respond(self, data, code=200, mime='application/json', filename=None):
        raw = (json.dumps(data) if mime == 'application/json' else data).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', f'{mime}; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        if filename:
            self.send_header('Content-Disposition', f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(raw)

    def allowed_host(self):
        hosts = {f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'}
        public = os.environ.get('RAILWAY_PUBLIC_DOMAIN')
        if public:
            hosts.add(public)
        return self.headers.get('Host') in hosts

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == '/health':
            return self.respond({'status': 'ok'})
        if not self.allowed_host():
            return self.respond({'error': 'Invalid host.'}, 403)
        if path == '/':
            return self.respond((HERE / 'dashboard.html').read_text(encoding='utf-8'), mime='text/html')
        if path in {'/references/'+name for name in SCHEMATICS}:
            filename=path.rsplit('/',1)[-1]
            data=(HERE/'references'/filename).read_bytes()
            self.send_response(200)
            self.send_header('Content-Type','image/svg+xml')
            self.send_header('Content-Length',str(len(data)))
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Security-Policy',"default-src 'none'; style-src 'unsafe-inline'")
            self.end_headers()
            return self.wfile.write(data)
        if path == '/references/GTLB-wide-base.jpg':
            picture = HERE.with_name('weekly-breakout-retest') / 'references' / 'GTLB-wide-base.jpg'
            if not picture.is_file():
                return self.respond({'error': 'Reference unavailable.'}, 404)
            data = picture.read_bytes()
            self.send_response(200)
            self.send_header('Content-Type', 'image/jpeg')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            return self.wfile.write(data)
        mode, _, action = path.lstrip('/').partition('/')
        if path in {'/status','/results.csv','/results.json','/settings'}:
            mode, action = 'retest', path.lstrip('/')
        if mode not in NAMES:
            return self.respond({'error': 'Unknown scanner.'}, 404)
        if action == 'settings':
            return self.respond(settings(mode))
        with self.lock:
            state = self.states[mode].copy()
            state['saved_available'] = self.saved_available
            if 'live_matches' in state:
                state['live_matches'] = list(state['live_matches'].values())
                state['outcome_counts'] = state['outcome_counts'].copy()
                state.pop('evaluated', None)
        if action == 'status':
            if 'report' in state:
                state['report'] = {key: val for key, val in state['report'].items() if key != 'rows'}
            # Rechecking exchange calendars is cheap and does not fetch prices.
            # Never present an archived or mid-scan older snapshot as current.
            minute=int(datetime.now(timezone.utc).timestamp()//60)
            venues={r.get('venue') for r in state.get('live_matches',[]) if r.get('venue')}
            state['current_market_cutoffs']={v:current_market_cutoff(v,minute) for v in venues}
            return self.respond(state)
        if action in {'results.csv', 'results.json'} and 'report' in state:
            if action.endswith('.csv'):
                return self.respond(weekly_app.csv_report(state['report']), mime='text/csv',
                                    filename=f'{mode}-results.csv')
            return self.respond(state['report'], filename=f'{mode}-results.json')
        return self.respond({'error': 'No report available.'}, 404)

    def do_POST(self):
        if not self.allowed_host():
            return self.respond({'error': 'Invalid host.'}, 403)
        path = urlsplit(self.path).path
        mode, _, action = path.lstrip('/').partition('/')
        if path in {'/scan','/stop','/clear','/restore'}:
            mode, action = 'retest', path.lstrip('/')
        if mode not in NAMES or action not in {'scan','stop','clear','restore'}:
            return self.respond({'error': 'Unknown scanner.'}, 404)
        host, origin = self.headers.get('Host'), self.headers.get('Origin')
        scheme = 'https' if host == os.environ.get('RAILWAY_PUBLIC_DOMAIN') else 'http'
        if origin and origin != f'{scheme}://{host}':
            return self.respond({'error': 'Origin does not match this dashboard.'}, 403)
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if self.headers.get_content_type() != 'application/json' or not 0 < length <= 16384:
                raise ValueError('Invalid scan request.')
            body = json.loads(self.rfile.read(length))
            if action == 'scan':
                work = prepare(mode, body)
            elif body != {}:
                raise ValueError('Invalid control request.')
        except (AttributeError, TypeError, ValueError) as error:
            return self.respond({'error': str(error)}, 400)
        with self.lock:
            state = self.states[mode]
            if action == 'stop':
                if state['running']:
                    self.cancel.set()
                    state['stopping'] = True
                return self.respond({'running': state['running']}, 202)
            if state['running']:
                return self.respond({'error': 'This scanner is already running.'}, 409)
            if action == 'clear':
                if state.get('cancelled') and state.get('done'):
                    snapshot = dict(state, live_matches=list(state['live_matches'].values()))
                    snapshot.pop('evaluated', None)
                    saved_scan(snapshot)
                    type(self).saved_available = True
                state.clear()
                state['running'] = False
                return self.respond({'cleared': True})
            if action == 'restore':
                return self.respond({'restored': True}) if self.restore() else self.respond({'error': 'No saved scan.'}, 404)
            self.cancel.clear()
            state.clear()
            state.update(running=True, done=0, scan_id=uuid4().hex, live_matches={}, outcome_counts={}, evaluated={})

        def progress(done, total):
            with self.lock:
                if not self.cancel.is_set():
                    state.update(done=done, total=total)

        def publish(row):
            key = (row.get('venue'), row.get('code'), row.get('symbol'))
            item = live_listing(row)
            with self.lock:
                if self.cancel.is_set():
                    return
                previous = state['evaluated'].get(key)
                current = 'qualifying' if item else row.get('status','unknown')
                counts = state['outcome_counts']
                if previous:
                    counts[previous] -= 1
                    if not counts[previous]:
                        del counts[previous]
                counts[current] = counts.get(current,0)+1
                state['evaluated'][key] = current
                if item:
                    state['live_matches'][key] = item
                else:
                    state['live_matches'].pop(key,None)

        def execute():
            try:
                report = work(progress, publish, self.cancel)
                with self.lock:
                    if self.cancel.is_set():
                        raise retest_app.ScanCancelled()
                    completed = dict(state, running=False, report=report, completed_at=datetime.now(timezone.utc).isoformat())
                    snapshot = dict(completed, live_matches=list(completed['live_matches'].values()))
                    snapshot.pop('evaluated', None)
                    saved_scan(snapshot)
                    type(self).saved_available = True
                    state.update(completed)
            except retest_app.ScanCancelled:
                with self.lock:
                    state.update(running=False, stopping=False, cancelled=True, completed_at=datetime.now(timezone.utc).isoformat())
                    if state.get('done') or state.get('live_matches'):
                        snapshot = dict(state, live_matches=list(state['live_matches'].values()))
                        snapshot.pop('evaluated', None)
                        saved_scan(snapshot)
                        type(self).saved_available = True
            except Exception as error:
                with self.lock:
                    state.update(running=False, error='The scan could not finish. Partial results remain available.')
                import logging
                logging.exception('Unified scan failed')


        threading.Thread(target=execute, daemon=True).start()
        return self.respond({'running': True}, 202)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--port', type=int, default=int(os.environ.get('PORT', 8767)))
    args = cli.parse_args()
    bind = '0.0.0.0' if os.environ.get('RAILWAY_ENVIRONMENT_ID') else '127.0.0.1'
    shared_store()  # fail startup if the configured database cannot be opened
    import_reference(shared_store())
    import_schematics(shared_store())
    Handler.restore()
    print(f'Stock Scanner Suite listening on {bind}:{args.port}', flush=True)
    with ThreadingHTTPServer((bind, args.port), Handler) as server:
        server.serve_forever()
