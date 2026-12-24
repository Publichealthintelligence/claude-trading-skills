"""Regression coverage for the independent, manual ETF ranking."""
import json
import threading
import time
import unittest
from collections import Counter
from datetime import datetime
from http.client import HTTPConnection
from unittest.mock import patch

import research_data as data
import research_server as server
from etf_performance import Window, returns, us_window, window_for
from thematic import reports

# Independent acceptance list from the owner's 24 December ranking.
REQUESTED = """
ACES AIQ ARKF ARKG ARKK ARKQ ARKW ARKX BATT BITQ BIZD BKCH BLOK BOTZ CGW CIBR CLOU
COPX CTEC DAPP DBA DRIV DTCR EBIZ ESPO ETHA FAN FBTC FDN FINX FIW FPX FTXL GAMR
GDX GDXJ GRID HACK HAIL HERO IBB IBIT IBUY ICLN IDRV IGV IHF IHI IPAY IPO ITA
ITB IYT JETS KARS KBE KRE KWEB LIT MOO NLR OIH ONLN PAVE PBW PHO PICK PSI
QCLN QTUM REMX ROBO ROBT SHLD SIL SILJ SKYY SLX SMH SNSR SOCL SOXX TAN UFO URA
URNM VEGI WCLD WGMI XAR XBI XES XHB XHE XHS XME XOP XPH XRT XSD XTL XTN
""".split()
WINDOW = Window('2026-12-23', '2026-12-22', '2026-12-18')


def bar(day, close):
    return (day, close, close, close, close)


def sample():
    return [bar(WINDOW.week_base, 100), bar(WINDOW.previous, 120), bar(WINDOW.session, 108)]


class ReturnTests(unittest.TestCase):
    def test_all_requested_exactly_once_and_existing_preserved(self):
        self.assertEqual(len(set(REQUESTED)), 102)
        book = reports([], data.universe())
        target = REQUESTED + ['MAGS', 'NUKZ', 'SRVR', 'URNJ']
        self.assertEqual(Counter(x['symbol'] for x in book['etfs']), Counter(target))
        all_funds = [x for x in data.universe() if x['instrument'] == 'ETF']
        self.assertEqual(len({x['symbol'] for x in all_funds}), 125)
        self.assertTrue(all(x['venue'] in {'NASDAQ','NYSEARCA','BATS'} for x in all_funds))

    def test_midweek_day_and_week_can_have_opposite_signs(self):
        metrics = returns(sample(), WINDOW)
        self.assertAlmostEqual(metrics['weekly_change_pct'], 8)
        self.assertAlmostEqual(metrics['daily_change_pct'], -10)
        self.assertEqual(metrics['weekly_session'], '2026-12-23')

    def test_monday_and_last_trading_day_of_short_week(self):
        monday = window_for(['2026-04-02','2026-04-06'])
        self.assertEqual(monday.previous, monday.week_base)
        self.assertEqual(monday.week_base, '2026-04-02')
        thursday = window_for(['2026-12-18','2026-12-21','2026-12-22','2026-12-23','2026-12-24'])
        self.assertEqual(thursday.week_base, '2026-12-18')
        self.assertEqual(thursday.previous, '2026-12-23')
        self.assertEqual(window_for(['2025-12-26','2025-12-29','2025-12-31','2026-01-02']).week_base,
                         '2025-12-26')

    def test_clock_does_not_freeze_before_open_or_early_close(self):
        def at(stamp):
            return us_window(datetime.fromisoformat(stamp+'+00:00'))
        self.assertEqual(at('2026-12-24T14:29'), WINDOW)
        self.assertTrue(at('2026-12-24T14:31').intraday)
        self.assertTrue(at('2026-12-24T17:59').intraday)
        close = Window('2026-12-24','2026-12-23','2026-12-18')
        self.assertEqual(at('2026-12-24T18:00'), close)
        self.assertEqual(at('2026-12-25T19:00'), close)
        self.assertEqual(at('2026-12-27T19:00'), close)
        self.assertEqual(at('2026-12-28T10:00'), close)
        monday = at('2026-12-28T14:31')
        self.assertEqual(monday.previous, '2026-12-24')
        self.assertEqual(monday.week_base, monday.previous)
        self.assertTrue(monday.intraday)

    def test_missing_invalid_or_conflicting_dates_cannot_fabricate_returns(self):
        bars = sample()
        for bad in [bars[:-1], bars[1:], bars[::2], bars+[bar(WINDOW.session, 109)],
                    bars[:-1]+[bar(WINDOW.session, 0)], bars[:-1]+[bar(WINDOW.session, float('nan'))]]:
            with self.assertRaises(ValueError):
                returns(bad, WINDOW)
        self.assertEqual(returns(bars+[bar('2026-12-24',800)], WINDOW), returns(bars,WINDOW))

    def test_reject_stale_and_wrong_currency_then_use_single_verified_source(self):
        row = next(x for x in data.universe() if x['symbol']=='IBIT')
        with patch.object(data, 'store') as cache, patch.object(data.feeds, 'yahoo') as primary, \
                patch.object(data.feeds, 'stock_analysis') as backup:
            for key in ('Yahoo Finance','Stock Analysis'):
                cache.return_value.gates[key].call.side_effect = lambda fn: fn()
            primary.return_value = ('Yahoo Finance','USD',sample()[:-1],'https://example.org/a')
            backup.return_value = ('Stock Analysis','USD',sample(),'https://example.org/b')
            result = data.evaluate_etf(row, WINDOW.session, refresh_window=WINDOW)
            self.assertEqual(result['provider'],'Stock Analysis')
            self.assertAlmostEqual(result['weekly_change_pct'],8)
            self.assertFalse(result['setups'])
            self.assertEqual(backup.call_args.kwargs['instrument'],'ETF')
            primary.return_value = ('Yahoo Finance','CAD',sample(),'https://example.org/a')
            backup.return_value = ('Stock Analysis','USD',sample()[1:],'https://example.org/b')
            result = data.evaluate_etf(row, WINDOW.session, refresh_window=WINDOW)
            self.assertEqual(result['status'],'unavailable')
            self.assertNotIn('weekly_change_pct',result)
            cache.return_value.get.assert_not_called()

    def test_ties_unavailable_and_old_snapshots(self):
        listings = [r for r in data.universe() if r['symbol'] in ['SHLD','IBIT','ETHA','WGMI','REMX']]
        values = {'SHLD':-1,'IBIT':2,'ETHA':2,'WGMI':20}
        rows = [dict(r,weekly_change_pct=values[r['symbol']],weekly_base_session=WINDOW.week_base)
                for r in listings if r['symbol'] in values]
        next(r for r in rows if r['symbol']=='WGMI').pop('weekly_base_session')
        items = reports(rows,listings)['etfs']
        self.assertEqual([i['symbol'] for i in items],['ETHA','IBIT','SHLD','REMX','WGMI'])
        self.assertIsNone(items[-1]['weekly_change_pct'])
        self.assertEqual(next(r for r in rows if r['symbol']=='WGMI')['weekly_change_pct'],20)


class RefreshTest(unittest.TestCase):
    def test_stop_preserves_progress_and_keeps_every_symbol_visible(self):
        funds = [r for r in data.universe() if r['instrument'] == 'ETF']
        job = dict(running=True, done=0, verified=0, total=len(funds), rows=[], started_at='now')
        flag = threading.Event()
        def stop_after_batch(row, as_of, *, refresh_window):
            flag.set()
            return dict(row, status='thematic evaluated', **returns(sample(), refresh_window))
        with patch.object(server, 'etf_state', job), patch.object(server, 'cancel', flag), \
                patch.object(server, 'us_window', return_value=WINDOW), patch.object(server, 'store'), \
                patch.object(server, 'evaluate_etf', side_effect=stop_after_batch):
            server.refresh_funds(funds)
            data_out = server.etf_response(dict(rows=[]), server.etf_snapshot())
        self.assertTrue(job['partial'])
        self.assertFalse(job['running'])
        self.assertEqual(job['done'], 4)
        rows = [r for group in data_out['thematic'].values() for r in group]
        self.assertEqual(len(rows), 125)
        self.assertEqual(sum(r['weekly_change_pct'] is None for r in rows), 121)

    def test_manual_api_scopes_locks_and_stock_isolation(self):
        saved = dict(running=False,rows=[],scan_id='unchanged',done=0,total=0)
        started,release = threading.Event(),threading.Event()
        symbols = []
        def evaluate(row, as_of, *, refresh_window):
            symbols.append(row['symbol'])
            started.set()
            release.wait(3)
            if row['symbol']=='WGMI':
                return dict(row,status='unavailable',setups=[])
            return dict(row,status='thematic evaluated',setups=[],**returns(sample(),refresh_window))

        with patch.object(server,'state',saved), patch.object(server,'etf_state',{}), \
                patch.object(server,'cancel',threading.Event()), patch.object(server,'saved') as persist, \
                patch.object(server,'store'), patch.object(server,'us_window',return_value=WINDOW), \
                patch.object(server,'evaluate_etf',side_effect=evaluate),patch.object(server,'evaluate') as stock, \
                server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler) as http:
            threading.Thread(target=http.serve_forever,daemon=True).start()
            def request(path, body=None, origin=None):
                conn = HTTPConnection('127.0.0.1',http.server_port,timeout=4)
                headers={'Content-Type':'application/json'}
                if origin: headers['Origin']=origin
                conn.request('GET' if body is None else 'POST',path,body,headers)
                reply=conn.getresponse()
                result=reply.status,json.loads(reply.read())
                conn.close()
                return result
            try:
                self.assertEqual(len(request('/etfs')[1]['thematic']['etfs']),106)
                self.assertEqual(request('/refresh-etfs','{}','https://bad.example')[0],403)
                self.assertEqual(request('/refresh-etfs','{"ticker":"ABC"}')[0],400)
                self.assertFalse(symbols)
                self.assertEqual(request('/refresh-etfs','{}'),(202,{'running':True,'total':125}))
                self.assertTrue(started.wait(2))
                self.assertEqual(request('/stop', '{}'), (202, {'stopping': False}))
                for endpoint in ('/refresh-etfs','/scan','/delete-saved','/restore','/clear'):
                    self.assertEqual(request(endpoint,'{}')[0],409)
                release.set()
                for _ in range(100):
                    if not server.etf_snapshot()['running']: break
                    time.sleep(.01)
                info = request('/status')[1]
                self.assertEqual(len(symbols),125)
                self.assertEqual(len(set(symbols)),125)
                self.assertEqual(info['etf_refresh']['verified'],124)
                self.assertFalse(info['etf_refresh']['running'])
                self.assertEqual(info['thematic']['etfs'][-1]['symbol'],'WGMI')
                self.assertEqual(info['scan_id'],'unchanged')
                self.assertEqual(request('/results.json')[1]['rows'],[])
                self.assertEqual(saved,dict(running=False,rows=[],scan_id='unchanged',done=0,total=0))
                stock.assert_not_called()
                persist.assert_not_called()
            finally:
                release.set()
                http.shutdown()
