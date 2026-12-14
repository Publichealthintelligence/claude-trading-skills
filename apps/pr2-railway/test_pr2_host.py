"""Regression tests for hosted transport, original ranking, and scan controls."""
import json
import os
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from pr2_host import (HostedWatchlist,REVISION,stock_groups,original,feeds,
    run_original,live_cards,rank_rows,report_view,save_snapshot,load_snapshot)

def example(symbol='TEST',status='matched',score=3):
    return dict(symbol=symbol,company='Test',venue='NYSE',code=symbol,currency='USD',
        groups=['Test Group'],status=status,weekly=('2026-12-04',100,104,95,101),
        support=('2026-10-02',99,102,98,100),weekly_confirmed='2026-12-04',
        last_candle='2026-12-04',completed_week='2026-12-04',latest_close=101,
        weekly_invalidation=95,trigger=103,score=score,pattern='bullish rejection candle',
        upside_pct=1.98,downside_pct=5.94)

class PR2HostedTests(unittest.TestCase):
    def test_exact_original_universe(self):
        self.assertEqual(len(feeds.universe(stock_groups())),2189)

    def test_original_eligibility_and_ranking_not_replaced(self):
        a=example('A',score=9)
        b=example('B',score=2)
        c=example('C',status='already triggered',score=0)
        # A PR 2 match remains eligible regardless of the distance from support,
        # the absent volume, or the later PR 24 detector's thresholds.
        a['support']=('2026-10-02',50,52,49,51)
        cards=live_cards([a,b,c])
        self.assertEqual([x['setups'][0]['eligible'] for x in cards],[True,True,False])
        self.assertEqual([x['setups'][0]['rank'] for x in cards],[2,1,None])
        self.assertEqual([x['symbol'] for x in rank_rows([a,b,c])],['B','A'])
        self.assertEqual(cards[0]['setups'][0]['entry_trigger'],103)
        self.assertIsNone(cards[0]['setups'][0]['signal_ohlcv']['volume'])

    def test_original_runner_equivalence_and_cancellation(self):
        # The real original.run is executed unchanged with deterministic feeds.
        values=[['Stock Name','Ticker','Group','Instrument Type','Exchange / Currency'],
                ['Test','TEST','Test Group','Stock','NYSE:TEST']]
        cutoff,ends,sessions=feeds.exchange_sessions('NYSE','2026-12-06')
        raw=[(day,8,9,7,8) for day in sessions[-90:]]
        with patch.object(feeds,'yahoo',return_value=('Yahoo Finance','USD',raw,'https://example.test')):
            baseline=original.run(values,'2026-12-06')
            observed=[]
            result=run_original(values,'2026-12-06',threading.Event(),observed.append,lambda a,b:None)
        self.assertEqual(result,baseline)
        self.assertEqual(len(observed),1)
        cancel=threading.Event()
        cancel.set()
        result=run_original(values,'2026-12-06',cancel,lambda r:None,lambda a,b:None)
        self.assertTrue(result['partial'])
        self.assertEqual(result['rows'],[])
        self.assertEqual(result['input_listings'],1)

    def test_public_transport_and_original_engine(self):
        HostedWatchlist.state={'running':False}
        HostedWatchlist.saved_available=False
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ,{
            'PR2_SCAN_PATH':str(Path(directory)/'saved.json'),'RAILWAY_PUBLIC_DOMAIN':'scanner.example.test'}):
            with ThreadingHTTPServer(('127.0.0.1',0),HostedWatchlist) as server:
                worker=threading.Thread(target=server.serve_forever,daemon=True)
                worker.start()
                base=f'http://127.0.0.1:{server.server_port}'
                host='scanner.example.test'
                def req(path,body=None,origin=None,name=host):
                    headers={'Host':name}
                    if origin is not None: headers['Origin']=origin
                    if body is not None: headers['Content-Type']='application/json'
                    return urlopen(Request(base+path,data=json.dumps(body).encode() if body is not None else None,
                                           headers=headers),timeout=5)
                try:
                    with req('/health') as r:
                        self.assertEqual(json.load(r)['original_revision'],REVISION)
                    with req('/?refresh=1') as r:
                        page=r.read()
                        for marker in (b'Stock Setup Scanner',b'Stop scan',b'Restore last scan',b'Clear results',
                                       b'Open TradingView chart',b'OHLCV CSV',b'Original PR 2'):
                            self.assertIn(marker,page)
                        self.assertNotIn(b'weekly-support-v2',page)
                    for path,body,origin,name,status in [
                        ('/',None,None,'evil.example.test',403),
                        ('/scan',{},'https://evil.example.test',host,403),
                        ('/scan',{'sheet':'private'},'https://'+host,host,400),
                        ('/restore',{},'https://'+host,host,404)]:
                        with self.assertRaises(HTTPError) as err:
                            req(path,body,origin,name)
                        self.assertEqual(err.exception.code,status)
                    with req('/references/ASA-entry-1.svg') as r:
                        self.assertIn(b'<svg',r.read())
                    report=dict(rows=[example()],input_listings=2189,counts={'matched':1},
                        shortlist=[example()],as_of='2026-12-06')
                    with patch.object(original,'run',return_value=report) as run:
                        with req('/scan',{'as_of':'2026-12-06'},'https://'+host) as r:
                            self.assertEqual(r.status,202)
                        for _ in range(100):
                            with req('/status') as r: state=json.load(r)
                            if not state['running']: break
                            time.sleep(.02)
                        self.assertEqual(len(feeds.universe(run.call_args.args[0])),2189)
                        self.assertEqual(run.call_args.args[1],'2026-12-06')
                    self.assertIn('report',state)
                    self.assertNotIn('rows',state['report'])
                    self.assertEqual(state['report']['data_coverage']['verified'],1)
                    self.assertTrue(state['saved_available'])
                    self.assertEqual(state['live_matches'][0]['setups'][0]['strategy'],'PR 2')
                    with req('/results.json') as r:
                        self.assertEqual(json.load(r)['rows'][0]['symbol'],'TEST')
                    with req('/results.csv') as r:
                        self.assertIn(b'TEST',r.read())
                    with req('/clear',{}) as r: self.assertEqual(r.status,200)
                    with req('/status') as r: self.assertEqual(json.load(r)['live_matches'],[])
                    with req('/restore',{}) as r: self.assertEqual(r.status,200)
                    with req('/status') as r: self.assertEqual(len(json.load(r)['live_matches']),1)
                    HostedWatchlist.state={'running':False}
                    self.assertTrue(HostedWatchlist.restore())
                    self.assertEqual(HostedWatchlist.state['report']['rows'][0]['symbol'],'TEST')
                finally:
                    server.shutdown()
                    worker.join(timeout=5)
