"""Exercise the HTTP entry points using deterministic completed sessions."""
import csv
import io
import json
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import app
import feeds


class DashboardTests(unittest.TestCase):
    def test_dashboard_scan_and_exports(self):
        app.Dashboard.state = {'running': False}
        with ThreadingHTTPServer(('127.0.0.1', 0), app.Dashboard) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            base = f'http://127.0.0.1:{server.server_port}'
            try:
                with urlopen(base, timeout=5) as page:
                    self.assertIn(b'Stock Groups to Watch', page.read())
                with self.assertRaises(HTTPError) as error:
                    urlopen(Request(base, headers={'Host': 'outside.example'}), timeout=5)
                self.assertEqual(error.exception.code, 403)
                _, _, days = feeds.exchange_sessions('NYSE', '2026-12-06')
                candles = 'ticker,exchange,currency,date,open,high,low,close\n' + '\n'.join(
                    f'ABC,NYSE,USD,{day},8,9,7,8' for day in days[-90:])
                sheet = ('Stock Name,Ticker,Group,Instrument Type,Exchange / Currency\n'
                         'Example,ABC,Test Group,Stock,NYSE:ABC')
                body = json.dumps(dict(sheet=sheet, candles=candles, as_of='2026-12-06')).encode()
                with urlopen(Request(base + '/scan', data=body,
                                     headers={'Content-Type': 'application/json'}), timeout=5) as response:
                    self.assertEqual(response.status, 202)
                for _ in range(100):
                    with urlopen(base + '/status', timeout=5) as response:
                        state = json.load(response)
                    if not state['running']:
                        break
                    time.sleep(.05)
                self.assertIn('report', state, state)
                self.assertEqual(state['report']['counts'], {'failed screen': 1})
                self.assertEqual(state['report']['completed_weeks'], ['2026-12-04'])
                with urlopen(base + '/report.json', timeout=5) as response:
                    report = json.load(response)
                self.assertEqual(report['rows'][0]['last_candle'], '2026-12-04')
                self.assertEqual(report['rows'][0]['candle_source'], 'Saved OHLC')
                with urlopen(base + '/report.csv', timeout=5) as response:
                    results = list(csv.DictReader(io.StringIO(response.read().decode())))
                self.assertEqual(results[0]['symbol'], 'ABC')
                self.assertEqual(results[0]['status'], 'failed screen')
            finally:
                server.shutdown()
                worker.join(timeout=5)
