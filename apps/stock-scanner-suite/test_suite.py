import json
import threading
import time
import unittest
import tempfile
from pathlib import Path
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

import server


class SuiteTests(unittest.TestCase):
    def test_approved_defaults_and_overrides(self):
        first = server.settings('reversal')
        second = server.settings('retest')
        self.assertEqual(first['support_weeks']['default'], 16)
        self.assertEqual(first['cost_pct']['default'], .20)
        self.assertEqual(second['volume_multiple']['default'], 1.04)
        self.assertEqual({k: value['default'] for k, value in first.items()}, server.parse({'hive_only': True}))
        with patch.object(server.weekly_app, 'run') as scan:
            server.prepare('reversal', {'settings': {'candidate_weeks': 2}})(print)
            self.assertEqual(scan.call_args.kwargs['rules']['candidate_weeks'], 2)
        self.assertTrue(second['include_wide_base']['default'])
        self.assertTrue(second['include_structure']['default'])
        with patch.object(server.retest_app, 'scan') as scan:
            server.prepare('retest', {'settings': {'volume_multiple': 1.0, 'USD': 8, 'include_wide_base': False, 'include_structure': False}})(print)
            self.assertFalse(scan.call_args.kwargs['include_wide_base'])
            self.assertFalse(scan.call_args.kwargs['include_structure'])
            self.assertEqual(scan.call_args.kwargs['rules'].volume_multiple, 1.0)
            self.assertEqual(scan.call_args.kwargs['price_floors']['USD'], 8)
        with self.assertRaises(ValueError):
            server.prepare('reversal', {'settings': {'candidate_weeks': 0}})

    def test_both_scanners_receive_same_store(self):
        sentinel = object()
        publisher = lambda row: None
        with patch.object(server, 'shared_store', return_value=sentinel), patch.object(server.weekly_app,'run') as reversal, patch.object(server.retest_app,'scan') as retest:
            server.prepare('reversal', {})(print, publisher)
            server.prepare('retest', {})(print, publisher)
            self.assertIs(reversal.call_args.kwargs['market_store'], sentinel)
            self.assertIs(retest.call_args.kwargs['market_store'], sentinel)
            self.assertIs(reversal.call_args.kwargs['on_result'], publisher)
            self.assertIs(retest.call_args.kwargs['on_result'], publisher)

    def test_fast_listing_publishes_before_slow_earlier_listing(self):
        sheet = [['Stock Name','Ticker','Group','Instrument Type','Exchange / Currency'],
                 ['Slow','SLOW','Test','Stock','NYSE:SLOW'],
                 ['Fast','FAST','Test','Stock','NYSE:FAST']]
        cutoff, ends, days = server.feeds.exchange_sessions('NYSE','2026-12-06')
        raw = [[day,8,9,7,8] for day in days[-90:]]
        for mode in server.NAMES:
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                release = threading.Event()
                published = []
                def yahoo(venue, code, cutoff, **kwargs):
                    if code=='SLOW' and not release.wait(3):
                        raise AssertionError('Fast result blocked by earlier slow stock')
                    records = [row+[100] for row in raw] if kwargs.get('volume') else raw
                    return 'Yahoo Finance','USD',records,'https://example.test'
                def publish(row):
                    published.append(row['symbol'])
                    if row['symbol']=='FAST':
                        release.set()
                path=Path(tmp)/'universe.csv'
                path.write_text('\n'.join(','.join(row) for row in sheet),encoding='utf-8')
                with patch.object(server.feeds,'yahoo',side_effect=yahoo), patch.object(server.retest_app,'TEMPLATE',path):
                    if mode=='reversal':
                        report=server.weekly_app.run(sheet,'2026-12-06',on_result=publish)
                    else:
                        report=server.retest_app.scan('2026-12-06',include_wide_base=False,include_structure=False,on_result=publish)
                self.assertEqual(published,['FAST','SLOW'])
                self.assertEqual([r['symbol'] for r in report['rows']],['SLOW','FAST'])

    def test_matches_available_before_scan_finishes_and_reset(self):
        server.Handler.states = {mode: {'running': False} for mode in server.NAMES}
        release = threading.Event()
        published = threading.Event()
        def prepare(mode, body):
            def work(progress, publish):
                first = dict(symbol='ABC', venue='NYSE', code='ABC', status='matched')
                publish(first)
                publish(first)  # retry must not duplicate
                publish(dict(symbol='BAD', venue='NYSE', code='BAD', status='failed screen'))
                publish(dict(symbol='WIDE', venue='NYSE', code='WIDE', status='failed screen',
                             wide_base={'status':'matched','entry_state':'structure watchlist'}))
                publish(dict(symbol='STRUCT', venue='NYSE', code='STRUCT', status='failed screen',
                             structure={'status':'matched','matches':[{'family':'imbalance retest'}]}))
                progress(4, 100)
                published.set()
                if not release.wait(5):
                    raise RuntimeError('Test synchronization timeout')
                return {'counts': {'matched':1}, 'rows':[first], 'as_of':'2026-12-06'}
            return work
        with ThreadingHTTPServer(('127.0.0.1',0),server.Handler) as http, patch.object(server,'prepare',prepare):
            thread=threading.Thread(target=http.serve_forever,daemon=True)
            thread.start()
            base=f'http://127.0.0.1:{http.server_port}'
            def start(mode):
                with urlopen(Request(base+'/'+mode+'/scan',b'{}',{'Content-Type':'application/json'})) as response:
                    self.assertEqual(response.status,202)
            def state(mode):
                with urlopen(base+'/'+mode+'/status') as response:
                    return json.load(response)
            try:
                start('retest')
                self.assertTrue(published.wait(3))
                live=state('retest')
                self.assertTrue(live['running'])
                self.assertNotIn('report',live)
                self.assertEqual([x['symbol'] for x in live['live_matches']],['ABC','WIDE','STRUCT'])
                self.assertFalse(state('reversal')['running'])
                release.set()
                for _ in range(60):
                    if not state('retest')['running']:
                        break
                    time.sleep(.05)
                final=state('retest')
                self.assertFalse(final['running'])
                self.assertEqual(len(final['live_matches']),3)
                self.assertIn('report',final)
                start('reversal')
                for _ in range(60):
                    if not state('reversal')['running']:
                        break
                    time.sleep(.05)
                self.assertEqual([x['symbol'] for x in state('reversal')['live_matches']],['ABC'])
                self.assertNotEqual(state('reversal')['scan_id'],final['scan_id'])
            finally:
                release.set()
                http.shutdown()
                thread.join(timeout=5)

    def test_independent_http_runs_and_exports(self):
        server.Handler.states = {mode: {'running': False} for mode in server.NAMES}
        def prepare(mode, body):
            def run(progress, publish):
                progress(1, 1)
                return {'counts': {'matched': 1}, 'rows': [{'symbol': mode}], 'as_of': body['as_of']}
            return run

        with ThreadingHTTPServer(('127.0.0.1', 0), server.Handler) as http, patch.object(server, 'prepare', prepare):
            thread = threading.Thread(target=http.serve_forever, daemon=True)
            thread.start()
            base = f'http://127.0.0.1:{http.server_port}'
            try:
                with urlopen(base + '/') as page:
                    html = page.read()
                    self.assertIn(b'Original Weekly Reversal', html)
                    self.assertIn(b'Restore defaults', html)
                with urlopen(base + '/references/GTLB-wide-base.jpg') as picture:
                    self.assertEqual(picture.headers.get_content_type(), 'image/jpeg')
                    self.assertTrue(picture.read().startswith(bytes([255,216])))
                bad = Request(base + '/reversal/scan', b'{}',
                              {'Content-Type': 'application/json', 'Origin': 'https://elsewhere.example'})
                with self.assertRaises(HTTPError) as error:
                    urlopen(bad)
                self.assertEqual(error.exception.code, 403)
                for mode in server.NAMES:
                    request = Request(base + '/' + mode + '/scan', b'{"as_of":"2026-12-06"}',
                                      {'Content-Type': 'application/json'})
                    with urlopen(request) as response:
                        self.assertEqual(response.status, 202)
                for mode in server.NAMES:
                    for _ in range(30):
                        with urlopen(base + '/' + mode + '/status') as response:
                            state = json.load(response)
                        if not state['running']:
                            break
                        time.sleep(.1)
                    self.assertEqual(state['report']['counts'], {'matched': 1})
                    with urlopen(base + '/' + mode + '/results.json') as response:
                        self.assertEqual(json.load(response)['rows'], [{'symbol': mode}])
                    with urlopen(base + '/' + mode + '/results.csv') as response:
                        self.assertIn(mode.encode(), response.read())
            finally:
                http.shutdown()
                thread.join(timeout=5)
