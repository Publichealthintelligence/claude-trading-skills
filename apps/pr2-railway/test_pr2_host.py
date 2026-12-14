"""Test the Railway transport separately from the unchanged PR 2 tests."""
import json
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from pr2_host import HostedWatchlist, REVISION, stock_groups, original, feeds

class PR2HostedTests(unittest.TestCase):
    def test_exact_original_universe(self):
        self.assertEqual(len(feeds.universe(stock_groups())), 2189)

    def test_public_transport_and_original_engine(self):
        HostedWatchlist.state = {'running': False}
        with ThreadingHTTPServer(('127.0.0.1', 0), HostedWatchlist) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            base = f'http://127.0.0.1:{server.server_port}'
            host = 'scanner.example.test'
            def req(path, body=None, origin=None, name=host):
                headers = {'Host': name}
                if origin is not None:
                    headers['Origin'] = origin
                if body is not None:
                    headers['Content-Type'] = 'application/json'
                return urlopen(Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                                      headers=headers), timeout=5)
            try:
                with patch.dict('os.environ', {'RAILWAY_PUBLIC_DOMAIN': host}):
                    with req('/health') as r:
                        self.assertEqual(json.load(r)['original_revision'], REVISION)
                    with req('/?refresh=1') as r:
                        page = r.read()
                        self.assertIn(b'Weekly Reversal Watchlist', page)
                        self.assertIn(b'Stock Groups to Watch', page)
                        self.assertIn(b'id="sheet" type="file" disabled', page)
                    for path, body, origin, name, status in [
                        ('/', None, None, 'evil.example.test', 403),
                        ('/scan', {}, 'https://evil.example.test', host, 403),
                        ('/scan', {'sheet':'private'}, 'https://' + host, host, 400),
                        ('/scan', {'candles':'private'}, 'https://' + host, host, 400)]:
                        with self.assertRaises(HTTPError) as err:
                            req(path, body, origin, name)
                        self.assertEqual(err.exception.code, status)
                    report = {'rows':[{'symbol':'TEST','status':'failed screen'}],
                              'input_listings':2189,'counts':{'failed screen':1},'shortlist':[]}
                    with patch.object(original, 'run', return_value=report) as run:
                        with req('/scan', {'as_of':'2026-12-06'}, 'https://' + host) as r:
                            self.assertEqual(r.status, 202)
                        for _ in range(100):
                            with req('/status') as r:
                                state=json.load(r)
                            if not state['running']:
                                break
                            time.sleep(.02)
                        self.assertIn('report', state)
                        self.assertNotIn('rows', state['report'])
                        self.assertEqual(len(feeds.universe(run.call_args.args[0])),2189)
                        self.assertEqual(run.call_args.args[1],'2026-12-06')
                        with req('/report.json') as r:
                            self.assertEqual(json.load(r)['rows'][0]['symbol'],'TEST')
                        with req('/report.csv') as r:
                            self.assertIn(b'TEST',r.read())
            finally:
                server.shutdown()
                worker.join(timeout=5)
