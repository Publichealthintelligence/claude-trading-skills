import json
import threading
import time
import unittest
import tempfile
from pathlib import Path
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request,urlopen
from unittest.mock import patch
import server


def example(symbol='ABC',family='weekly demand reversal'):
    return dict(symbol=symbol,venue='NYSE',code=symbol,company=symbol,
        currency='USD',latest_close=10,completed_week='2026-12-04',
        demand=dict(status='matched',matches=[dict(family=family,state='pending breakout',
            score=75,support=9.5,trigger=10.1,invalidation=9.5,latest_close=10)]),
        status='failed screen')


class SuiteTests(unittest.TestCase):
    def test_single_scan_wiring(self):
        self.assertEqual(list(server.NAMES),['retest'])
        self.assertEqual(server.settings('retest'),{})
        sentinel=object()
        publish=lambda row:None
        with patch.object(server,'shared_store',return_value=sentinel), patch.object(server.retest_app,'scan',return_value={'rows':[]}) as scan:
            server.prepare('retest',{'as_of':'2026-12-06'})(print,publish)
            self.assertEqual(scan.call_count,1)
            for option in ('include_wide_base','include_structure','include_demand','unified_mode'):
                self.assertTrue(scan.call_args.kwargs[option])
            self.assertIs(scan.call_args.kwargs['market_store'],sentinel)
            self.assertIs(scan.call_args.kwargs['on_result'],publish)
        with self.assertRaises(ValueError):
            server.prepare('retest',{'settings':{'hive_only':True}})

    def test_major_listings_present(self):
        rows=server.feeds.universe(server.feeds.csv_values(server.TEMPLATE.read_text(encoding='utf-8-sig')))
        expected=set('AAPL NVDA MSFT AMZN GOOGL GOOG TSLA META AVGO LLY BRK.B WMT JPM MU V AMD XOM JNJ MA ABBV COST PLTR CVX KO PG CSCO HD MRK GE BAC ORCL PANW UNH INTC PM RTX MS CAT AMAT AMGN TXN TMO ANET LRCX NFLX CRWD WFC GS LIN IBM DELL DIS GEV GILD AXP APH VZ C MCD PEP KLAC TMUS ABT NEE UNP BLK WELL QCOM DE ADI COP PFE DHR SCHW CRM T TJX ISRG CB LMT APP ACN MRVL BA VRTX ETN SPGI UBER LOW STX PGR BMY MO SBUX ADP MCK PLD WDC MDT PH'.split())
        found={r['code'].replace('-','.') for r in rows if r['venue'] in ('NYSE','NASDAQ','NYSEAMERICAN') and r['instrument'].casefold() in ('stock','adr')}
        self.assertFalse(expected-found,expected-found)

    def test_fast_listing_publishes_before_slow_one(self):
        cutoff,ends,days=server.feeds.exchange_sessions('NYSE','2026-12-06')
        raw=[[day,8,9,7,8,100] for day in days[-90:]]
        release=threading.Event();published=[];calls=[]
        def yahoo(venue,code,cutoff,**kwargs):
            calls.append(code)
            if code=='SLOW' and not release.wait(3):
                raise AssertionError('Earlier slow listing blocked a completed listing')
            return 'Yahoo Finance','USD',raw,'https://example.test'
        def publish(row):
            published.append(row['symbol'])
            if row['symbol']=='FAST':
                release.set()
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'universe.csv'
            path.write_text('Stock Name,Ticker,Group,Instrument Type,Exchange / Currency\nSlow,SLOW,Test,Stock,NYSE:SLOW\nFast,FAST,Test,Stock,NYSE:FAST\n',encoding='utf-8')
            with patch.object(server.feeds,'yahoo',side_effect=yahoo),patch.object(server.retest_app,'TEMPLATE',path):
                report=server.retest_app.scan('2026-12-06',include_wide_base=False,
                    include_structure=False,include_demand=False,unified_mode=True,on_result=publish)
        self.assertEqual(published,['FAST','SLOW'])
        self.assertEqual([r['symbol'] for r in report['rows']],['SLOW','FAST'])
        self.assertCountEqual(calls,['SLOW','FAST'])

    def test_single_http_scan_live_results_retry_and_exports(self):
        server.Handler.states={'retest':{'running':False}}
        release=threading.Event();published=threading.Event()
        def prepare(mode,body):
            def work(progress,publish):
                first=example()
                publish(first);publish(first)
                publish(dict(symbol='BAD',venue='NYSE',code='BAD',status='missing data'))
                publish(example('WIDE','wide accumulation'))
                progress(3,100);published.set()
                if not release.wait(5):raise RuntimeError('synchronization timeout')
                publish(example('BAD'))
                return server.final_report({'rows':[first,example('WIDE','wide accumulation'),example('BAD')],
                    'counts':{'matched':3},'as_of':'2026-12-06'})
            return work
        with ThreadingHTTPServer(('127.0.0.1',0),server.Handler) as http,patch.object(server,'prepare',prepare):
            thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
            base=f'http://127.0.0.1:{http.server_port}'
            def start(path='/scan'):
                return urlopen(Request(base+path,b'{}',{'Content-Type':'application/json'}),timeout=5)
            def state():
                with urlopen(base+'/status',timeout=5) as response:return json.load(response)
            try:
                with urlopen(base,timeout=5) as page:
                    html=page.read()
                    self.assertEqual(html.count(b'<button'),3)
                    self.assertEqual(html.count(b'type="submit"'),1)
                    self.assertIn(b'Stock Setup Scanner',html)
                    self.assertNotIn(b'Original Weekly Reversal',html)
                with self.assertRaises(HTTPError) as old:
                    start('/reversal/scan')
                self.assertEqual(old.exception.code,404)
                with self.assertRaises(HTTPError) as bad:
                    urlopen(Request(base+'/scan',b'{}',{'Content-Type':'application/json','Origin':'https://elsewhere.example'}))
                self.assertEqual(bad.exception.code,403)
                with start() as response:self.assertEqual(response.status,202)
                self.assertTrue(published.wait(3))
                live=state()
                self.assertTrue(live['running']);self.assertNotIn('report',live);self.assertNotIn('completed_at',live)
                self.assertEqual([r['symbol'] for r in live['live_matches']],['ABC','WIDE'])
                self.assertEqual(live['outcome_counts'],{'qualifying':2,'missing data':1})
                with self.assertRaises(HTTPError) as duplicate:start('/retest/scan')
                self.assertEqual(duplicate.exception.code,409)
                release.set()
                for _ in range(100):
                    if not state()['running']:break
                    time.sleep(.05)
                final=state()
                self.assertRegex(final['completed_at'],r'^\d{4}-\d{2}-\d{2}T.*\+00:00
                self.assertEqual(final['outcome_counts'],{'qualifying':3})
                self.assertEqual(final['report']['qualified_listings'],3)
                self.assertEqual(len(final['live_matches']),3)
                with urlopen(base+'/results.json',timeout=5) as response:
                    self.assertEqual(len(json.load(response)['rows']),3)
                with urlopen(base+'/results.csv',timeout=5) as response:
                    self.assertIn(b'ABC',response.read())
                with urlopen(base+'/references/GTLB-wide-base.jpg',timeout=5) as picture:
                    self.assertEqual(picture.headers.get_content_type(),'image/jpeg')
                    self.assertTrue(picture.read().startswith(bytes([255,216])))
                with start() as response:self.assertEqual(response.status,202)
                self.assertNotEqual(state()['scan_id'],final['scan_id'])
            finally:
                release.set();http.shutdown();thread.join(timeout=5)


if __name__=='__main__':
    unittest.main()
)
                self.assertEqual(final['outcome_counts'],{'qualifying':3})
                self.assertEqual(final['report']['qualified_listings'],3)
                self.assertEqual(len(final['live_matches']),3)
                with urlopen(base+'/results.json',timeout=5) as response:
                    self.assertEqual(len(json.load(response)['rows']),3)
                with urlopen(base+'/results.csv',timeout=5) as response:
                    self.assertIn(b'ABC',response.read())
                with urlopen(base+'/references/GTLB-wide-base.jpg',timeout=5) as picture:
                    self.assertEqual(picture.headers.get_content_type(),'image/jpeg')
                    self.assertTrue(picture.read().startswith(bytes([255,216])))
                with start() as response:self.assertEqual(response.status,202)
                self.assertNotEqual(state()['scan_id'],final['scan_id'])
            finally:
                release.set();http.shutdown();thread.join(timeout=5)


if __name__=='__main__':
    unittest.main()
