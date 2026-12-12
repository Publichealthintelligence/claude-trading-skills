"""Serve both stock scanners through one cross-platform dashboard."""
import argparse
import json
import os
import sys
import threading
from copy import deepcopy
from uuid import uuid4
from datetime import date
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
from retest import PARAMETERS, Rules, parse_rules
from reversal_settings import FIELDS, parse

NAMES = {'reversal': 'Original Weekly Reversal', 'retest': 'Weekly Breakout Retest'}
TEMPLATE = retest_app.TEMPLATE


@lru_cache(maxsize=1)
def shared_store():
    return default_store()


def settings(mode):
    if mode == 'reversal':
        return {k: dict(label=label, default=True if k == 'hive_only' else default, min=lo, max=hi, step=step)
                for k, (label, default, lo, hi, step) in FIELDS.items()}
    defaults = Rules()
    result = {k: dict(label=f'{label} ({unit})', min=lo, max=hi,
                      step=1 if unit == 'weeks' else 'any',
                      default=round(getattr(defaults, k) * (100 if unit == '%' else 1), 6))
              for k, (label, lo, hi, unit) in PARAMETERS.items()}
    result['include_structure'] = dict(label='Include experimental structural recognition engine', default=True)
    result['include_wide_base'] = dict(label='Include wide weekly bases (weekly, monthly and quarterly bullish)', default=True)
    result['require_gap'] = dict(label='Require weekly fair value gap', default=False)
    for currency in feeds.FLOORS:
        label, default, lo, hi, step = FIELDS[currency]
        result[currency] = dict(label=label, default=default, min=lo, max=hi, step=step)
    return result


def prepare(mode, body):
    cutoff = date.fromisoformat(body.get('as_of') or weekly_app.today()).isoformat()
    if cutoff > weekly_app.today():
        raise ValueError('The scan date cannot be in the future.')
    values = body.get('settings', {})
    if not isinstance(values, dict):
        raise ValueError('Scanner settings must be an object.')
    if mode == 'reversal':
        rules = parse({'hive_only': True, **values})
        return lambda progress, publish=lambda row: None: weekly_app.run(
            feeds.csv_values(TEMPLATE.read_text(encoding='utf-8-sig')), cutoff, rules=rules,
            progress=progress, market_store=shared_store(), on_result=publish)
    gap = values.get('require_gap', False)
    if not isinstance(gap, bool):
        raise ValueError('The gap setting must be on or off.')
    wide = values.get('include_wide_base', True)
    if not isinstance(wide, bool):
        raise ValueError('Wide base setting must be on or off.')
    structure = values.get('include_structure', True)
    if not isinstance(structure, bool):
        raise ValueError('The structural engine setting must be on or off.')
    rules = parse_rules({k: v for k, v in values.items() if k not in {*feeds.FLOORS, 'require_gap', 'include_wide_base', 'include_structure'}}, gap)
    floors = {k: v for k, v in parse({k: v for k, v in values.items() if k in feeds.FLOORS}).items()
              if k in feeds.FLOORS}
    return lambda progress, publish=lambda row: None: retest_app.scan(cutoff, rules=rules, price_floors=floors, include_wide_base=wide, include_structure=structure, progress=progress, market_store=shared_store(), on_result=publish)


class Handler(BaseHTTPRequestHandler):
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
        if mode not in NAMES:
            return self.respond({'error': 'Unknown scanner.'}, 404)
        if action == 'settings':
            return self.respond(settings(mode))
        with self.lock:
            state = self.states[mode].copy()
            if 'live_matches' in state:
                state['live_matches'] = list(state['live_matches'].values())
        if action == 'status':
            if 'report' in state:
                state['report'] = {key: val for key, val in state['report'].items() if key != 'rows'}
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
        mode, _, action = urlsplit(self.path).path.lstrip('/').partition('/')
        if mode not in NAMES or action != 'scan':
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
            work = prepare(mode, body)
        except (AttributeError, TypeError, ValueError) as error:
            return self.respond({'error': str(error)}, 400)
        with self.lock:
            state = self.states[mode]
            if state['running']:
                return self.respond({'error': 'This scanner is already running.'}, 409)
            state.clear()
            state.update(running=True, done=0, scan_id=uuid4().hex, live_matches={})

        def progress(done, total):
            with self.lock:
                state.update(done=done, total=total)

        def publish(row):
            # Store only qualifying results, independently of data acquisition order.
            # Copy before ranking mutates report rows at the end of the scan.
            key = (row.get('venue'), row.get('code'), row.get('symbol'))
            wide = row.get('wide_base') or {}
            match = row.get('status') == 'matched'
            wide_match = mode == 'retest' and wide.get('status') == 'matched'
            structure_match = mode == 'retest' and bool(row.get('structure', {}).get('matches'))
            with self.lock:
                if match or wide_match or structure_match:
                    state['live_matches'][key] = deepcopy(row)
                else:
                    state['live_matches'].pop(key, None)

        def execute():
            try:
                report = work(progress, publish)
            except Exception as error:
                with self.lock:
                    state.update(running=False, error=str(error))
            else:
                with self.lock:
                    state.update(running=False, report=report)

        threading.Thread(target=execute, daemon=True).start()
        return self.respond({'running': True}, 202)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--port', type=int, default=int(os.environ.get('PORT', 8767)))
    args = cli.parse_args()
    bind = '0.0.0.0' if os.environ.get('RAILWAY_ENVIRONMENT_ID') else '127.0.0.1'
    shared_store()  # fail startup if the configured database cannot be opened
    print(f'Stock Scanner Suite listening on {bind}:{args.port}', flush=True)
    with ThreadingHTTPServer((bind, args.port), Handler) as server:
        server.serve_forever()
