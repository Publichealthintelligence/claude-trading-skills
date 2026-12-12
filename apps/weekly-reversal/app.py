"""Local web dashboard and command-line runner."""
import argparse
import csv
import io
import json
import os
import webbrowser
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from zoneinfo import ZoneInfo

import feeds
import scanner
from market_store import coverage
from reversal_settings import DEFAULTS

FILE = Path(__file__).with_name('dashboard.html')
TEMPLATE = FILE.with_name('stock_groups_template.csv')
TEMPLATE_URL = ('https://raw.githubusercontent.com/Publichealthintelligence/'
                'claude-trading-skills/weekly-reversal-app/apps/weekly-reversal/'
                'stock_groups_template.csv')


def stock_groups(content=None):
    if content:
        return feeds.csv_values(content), 'Uploaded Stock Groups CSV'
    if os.environ.get('WEEKLY_SHEET_ID', '').strip():
        return feeds.sheet_values(), 'Live Google Sheet'
    try:
        return feeds.csv_values(feeds.request(TEMPLATE_URL)), 'GitHub Stock Groups template'
    except OSError as error:
        if TEMPLATE.is_file():
            return (feeds.csv_values(TEMPLATE.read_text(encoding='utf-8-sig')),
                    'Included Stock Groups snapshot (GitHub unavailable)')
        raise ValueError('GitHub template unavailable. Check your connection and retry.') from error


FUND_GROUPS = {'investment funds and trusts', 'closed end funds', 'utility debt securities'}
SIGNAL_STATUSES = {'matched', 'awaiting daily', 'already triggered', 'invalidated',
                   'failed screen', 'at trigger'}
EXPECTED_ERRORS = (ValueError, KeyError, IndexError, TypeError, URLError, OSError)


def group_focus(results, matches):
    """Summarize every match, including those outside the displayed shortlist."""
    totals = {}
    for result in results:
        if result['status'] == 'excluded instrument':
            continue
        for name in result['groups']:
            group = totals.setdefault(name, dict(group=name, eligible=0, evaluated=0, matches=0))
            group['eligible'] += 1
            group['evaluated'] += result['status'] in SIGNAL_STATUSES
    for result in matches:
        for name in result['groups']:
            group = totals[name]
            group['matches'] += 1
            group.setdefault('best_symbol', result['symbol'])
    active = [group for group in totals.values() if group['matches']]
    for group in active:
        group['match_pct'] = 100 * group['matches'] / group['evaluated']
    return sorted(active, key=lambda g: (-g['matches'], -g['match_pct'], g['group'].casefold()))


def run(values, as_of, saved=None, progress=lambda done, total: None, *, rules=DEFAULTS, market_store=None, on_result=lambda row: None):
    listings = feeds.universe(values)
    if not listings:
        raise ValueError('The sheet has no ticker rows.')
    alerts, controls, results = [], [], []
    yahoo_limited = threading.Event()

    def evaluate(ticker):
        result = dict(ticker)
        if (ticker['instrument'].casefold() not in {'stock', 'adr'}
                or {group.casefold() for group in ticker['groups']} & FUND_GROUPS):
            return dict(result, status='excluded instrument'), [], []
        venue, code = ticker['venue'], ticker['code']
        if not venue or not code:
            return dict(result, status='unresolved listing',
                        reason='A supported exchange and ticker are required.'), [], []
        try:
            cutoff, ends, sessions = feeds.exchange_sessions(venue, as_of)
        except (KeyError, ValueError) as error:
            return dict(result, status='unresolved calendar', reason=str(error)), [], []
        result['completed_week'] = cutoff
        attempts = []
        if saved is not None:
            def saved_feed():
                entry = saved.get((venue, code)) or saved.get((venue, ticker['symbol']))
                if not entry:
                    raise feeds.FeedError('missing data', 'No saved candles for this sheet listing.')
                return 'Saved OHLC', *entry, None
            providers = [('Saved OHLC', saved_feed)]
        elif market_store is not None:
            providers = [(provider, lambda p=provider: market_store.get(p, venue, code, cutoff))
                         for provider in ('Yahoo Finance', 'Stock Analysis')]
        else:
            providers = [('Yahoo Finance', lambda: feeds.yahoo(venue, code, cutoff)),
                         ('Stock Analysis', lambda: feeds.stock_analysis(venue, code))]
        failures = []
        for provider, get in providers:
            if market_store is None and provider == 'Yahoo Finance' and yahoo_limited.is_set():
                attempts.append('Yahoo Finance skipped after HTTP 429 in this run.')
                continue
            try:
                source, currency, raw, url, *access = get()
                bars = feeds.verified_bars(raw, cutoff, sessions, ends)
                if currency not in feeds.FLOORS:
                    raise feeds.FeedError('unresolved currency', f'Unsupported currency {currency!r}')
                floor = rules[currency]
            except feeds.FeedError as error:
                attempts.append(f'{provider}: {error}')
                failures.append(error.status)
                continue
            except EXPECTED_ERRORS as error:
                if provider == 'Yahoo Finance' and isinstance(error, HTTPError) and error.code == 429:
                    yahoo_limited.set()
                attempts.append(f'{provider}: {error}')
                failures.append('missing data')
                continue
            setup = (scanner.screen(bars, rules) if bars[-1].close >= floor
                     else {'status': 'below price floor'})
            h, c = scanner.history(bars, ends, floor, rules)
            report = dict(result, **setup, candle_source=source, source_url=url,
                          last_candle=bars[-1].day, latest_close=bars[-1].close,
                          currency=currency, price_floor=floor, attempts=attempts,
                          data_access=access[0] if access else 'direct feed',
                          historical=scanner.summary(h, rules))
            return report, h, c
        priority = ('stale data', 'insufficient data', 'unresolved currency', 'unresolved listing', 'rate limited')
        status = next((status for status in priority if status in failures), 'missing data')
        return dict(result, status=status, attempts=attempts), [], []

    # Publish in completion order, retain original universe order for exports.
    evaluated = [None] * len(listings)
    with ThreadPoolExecutor(max_workers=4) as pool:
        pending = {pool.submit(evaluate, listing): i for i, listing in enumerate(listings)}
        for done, future in enumerate(as_completed(pending), 1):
            item = future.result()
            evaluated[pending[future]] = item
            on_result(item[0])
            progress(done, len(listings))
    for result, historical, comparison in evaluated:
        results.append(result)
        alerts.extend(historical)
        controls.extend(comparison)
    # One bounded recovery pass for unavailable feeds. Keep a single final row per listing.
    if market_store is not None:
        retry = [i for i, r in enumerate(results) if r['status'] in
                 {'rate limited', 'missing data', 'stale data', 'insufficient data'}]
        if retry:
            market_store.wait_for_recovery()
        with ThreadPoolExecutor(max_workers=4) as pool:
            pending = {pool.submit(evaluate, listings[i]): i for i in retry}
            recovered = {}
            for future in as_completed(pending):
                i = pending[future]
                row, h, c = future.result()
                row['attempts'] = results[i].get('attempts', []) + ['Recovery pass'] + row.get('attempts', [])
                results[i] = row
                recovered[i] = (h, c)
                on_result(row)
            for i in retry:
                h, c = recovered[i]
                alerts.extend(h)
                controls.extend(c)
    matches = sorted((r for r in results if r['status'] == 'matched'),
                     key=lambda r: (r['score'], r['symbol'], r['venue']))
    for rank, setup in enumerate(matches, 1):
        setup['rank'] = rank
    counts = dict(Counter(row['status'] for row in results))
    return dict(input_listings=len(listings), counts=counts, data_coverage=coverage(results),
                evaluated=sum(counts.get(k, 0) for k in SIGNAL_STATUSES | {'below price floor'}),
                pattern_evaluated=sum(counts.get(k, 0) for k in SIGNAL_STATUSES),
                shortlist=matches[:10], rows=results, stock_groups=group_focus(results, matches),
                sources=dict(Counter(row['candle_source'] for row in results if 'candle_source' in row)),
                completed_weeks=sorted({row['completed_week'] for row in results if 'completed_week' in row}),
                chart_setups=scanner.summary(alerts, rules), daily_only_comparison=scanner.summary(controls, rules),
                price_floors={currency: rules[currency] for currency in feeds.FLOORS}, as_of=as_of, rules=rules)


def csv_report(report):
    output = io.StringIO()
    fields = sorted(set().union(*(row.keys() for row in report['rows'])))
    writer = csv.DictWriter(output, fields)
    writer.writeheader()
    for row in report['rows']:
        writer.writerow({key: json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list, tuple))
                         else ("'" + value if isinstance(value, str) and value.startswith(('=', '+', '-', '@'))
                               else value) for key, value in row.items()})
    return output.getvalue()


def today():
    return datetime.now(ZoneInfo('Europe/London')).date().isoformat()


class Dashboard(BaseHTTPRequestHandler):
    state = {'running': False}
    lock = threading.Lock()

    def respond(self, body, mime='application/json', status=HTTPStatus.OK):
        data = body.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', mime + '; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def local_host(self):
        port = self.server.server_port
        return self.headers.get('Host') in {f'127.0.0.1:{port}', f'localhost:{port}'}

    def do_GET(self):
        if not self.local_host():
            self.respond('{}', status=HTTPStatus.FORBIDDEN)
            return
        if self.path == '/':
            self.respond(FILE.read_text(encoding='utf-8'), 'text/html')
        elif self.path == '/status':
            with self.lock:
                state = dict(self.state)
            state['universe_source'] = ('Live Google Sheet' if os.environ.get('WEEKLY_SHEET_ID', '').strip()
                                        else 'GitHub Stock Groups template')
            report = state.pop('report', None)
            if report:
                state['report'] = {k: v for k, v in report.items() if k != 'rows'}
            self.respond(json.dumps(state))
        elif self.path in {'/report.csv', '/report.json'}:
            with self.lock:
                report = self.state.get('report')
            if report is None:
                self.respond('{}', status=HTTPStatus.NOT_FOUND)
            elif self.path.endswith('.csv'):
                self.respond(csv_report(report), 'text/csv')
            else:
                self.respond(json.dumps(report))
        else:
            self.respond('{}', status=HTTPStatus.NOT_FOUND)

    def do_POST(self):
        if not self.local_host():
            self.respond('{}', status=HTTPStatus.FORBIDDEN)
            return
        if self.path != '/scan' or self.headers.get_content_type() != 'application/json':
            self.respond('{}', status=HTTPStatus.BAD_REQUEST)
            return
        origin = self.headers.get('Origin')
        if origin and origin != f'http://{self.headers.get("Host")}':
            self.respond('{}', status=HTTPStatus.FORBIDDEN)
            return
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 100_000_000:
                raise ValueError('Invalid request size. The upload limit is 100 MB.')
            data = json.loads(self.rfile.read(size))
            as_of = date.fromisoformat(data.get('as_of') or today()).isoformat()
            if as_of > today():
                raise ValueError('The scan date cannot be in the future.')
        except (AttributeError, TypeError, ValueError) as error:
            self.respond(json.dumps({'error': str(error)}), status=HTTPStatus.BAD_REQUEST)
            return
        with self.lock:
            if self.state['running']:
                self.respond('{"error":"A scan is already running."}', status=HTTPStatus.CONFLICT)
                return
            self.state.clear()
            self.state.update(running=True, done=0, total=None)
        threading.Thread(target=self.scan, args=(data, as_of), daemon=True).start()
        self.respond('{"running":true}', status=HTTPStatus.ACCEPTED)

    @classmethod
    def scan(cls, data, as_of):
        def progress(done, total):
            with cls.lock:
                cls.state.update(done=done, total=total)

        try:
            values, source = stock_groups(data.get('sheet'))
            saved = feeds.saved_values(data['candles']) if data.get('candles') else None
            report = run(values, as_of, saved, progress)
            report['universe_source'] = source
        except Exception as error:
            with cls.lock:
                cls.state.update(running=False, error=str(error))
        else:
            with cls.lock:
                cls.state.update(running=False, report=report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--open-browser', action='store_true')
    parser.add_argument('--cli', action='store_true', help='Run without the dashboard')
    parser.add_argument('--sheet-csv', type=Path)
    parser.add_argument('--candles-csv', type=Path)
    parser.add_argument('--as-of', type=date.fromisoformat, help='Exchange weeks ending before this date')
    parser.add_argument('--output', type=Path, default=Path('weekly_report.json'))
    args = parser.parse_args()
    if args.cli:
        values, source = stock_groups(args.sheet_csv.read_text(encoding='utf-8-sig') if args.sheet_csv else None)
        saved = (feeds.saved_values(args.candles_csv.read_text(encoding='utf-8-sig'))
                 if args.candles_csv else None)
        cutoff = args.as_of.isoformat() if args.as_of else today()
        if cutoff > today():
            parser.error('The scan date cannot be in the future.')
        report = run(values, cutoff, saved)
        report['universe_source'] = source
        args.output.write_text(csv_report(report) if args.output.suffix.lower() == '.csv'
                               else json.dumps(report, indent=2), encoding='utf-8')
        print(json.dumps(report['counts']))
    else:
        print(f'Open http://127.0.0.1:{args.port}')
        with ThreadingHTTPServer(('127.0.0.1', args.port), Dashboard) as app:
            if args.open_browser:
                threading.Thread(target=webbrowser.open, args=(f'http://127.0.0.1:{args.port}',),
                                 daemon=True).start()
            app.serve_forever()


if __name__ == '__main__':
    main()
