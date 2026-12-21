import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
from research import discover
from research_examples import history
import research_server as server
import research_data as data
from datetime import date
from market_store import MarketStore
class ResearchIntegrationTests(unittest.TestCase):
    def test_exports_rank_and_archives(self):
        r=dict(symbol='TEST',company='Example',venue='NYSE',code='TEST',groups=['Group'],market_cutoff='2026-12-16',status='evaluated',setups=[discover(history('APLD'))])
        self.assertIn('TEST',server.compact_csv([r]))
        self.assertIn('support_kind',server.evidence_csv([r]))
        self.assertEqual(server.response_data({'rows':[r]})['ranked'][0]['setup']['status'],'strong_await_pullback')
        with TemporaryDirectory() as tmp:
            db=MarketStore(Path(tmp)/'ohlcv.sqlite3')
            with db.connect() as con:
                con.execute('CREATE TABLE daily_discovery_v1_saved (id INTEGER PRIMARY KEY,payload TEXT NOT NULL)')
                con.execute("INSERT INTO daily_discovery_v1_saved VALUES (1,'old')")
            with patch.object(server,'store',return_value=db):
                self.assertIsNone(server.saved())
                server.saved({'rows':[r]})
                self.assertEqual(server.saved()['rows'][0]['symbol'],'TEST')
                with db.connect() as con:self.assertEqual(con.execute('SELECT payload FROM daily_discovery_v1_saved').fetchone()[0],'old')
    def test_scan_reports_attempts_separately_from_verified_and_storage(self):
        rows=[dict(symbol='A',venue='NYSE',code='A',status='evaluated',setups=[],data_access='full download (cache write unavailable)'),
              dict(symbol='B',venue='NYSEARCA',code='B',status='thematic evaluated',setups=[]),
              dict(symbol='C',venue='NYSE',code='C',status='unavailable',setups=[]),
              dict(symbol='D',venue='NYSE',code='D',status='excluded price floor',setups=[])]
        result=server.response_data({'rows':rows,'done':4})
        self.assertEqual([result[k] for k in ('verified_stocks','verified_etfs','unavailable','excluded','cache_failures')],[1,1,1,1,1])

    def test_top_twenty_distinct_and_csv_order(self):
        import csv, io
        rows=[]
        for i in range(30):
            setup=dict(status='strong_near_support' if i<25 else 'strong_await_pullback',quality_score=i,setup='test',lower_wick_pct=50+i*.5,close_position=.8)
            rows.append(dict(symbol=f'T{i}',company='Example',venue='NYSE',code=f'T{i}',status='evaluated',setups=[setup]))
        rows.append(dict(rows[24],venue='NASDAQ'))
        result=server.response_data({'rows':rows})
        symbols=[x['listing']['symbol'] for x in result['ranked']]
        self.assertEqual(symbols,[f'T{i}' for i in range(29,9,-1)])
        self.assertEqual(result['strong_count'],31)
        self.assertEqual([r['ticker'] for r in csv.DictReader(io.StringIO(server.compact_csv(rows)))],symbols)
        self.assertEqual(len(server.shortlist(rows[:2])),2)
        self.assertEqual(len(result['rows']),31)
        self.assertEqual(result['distinct_strong_count'],30)
        self.assertEqual(result['rows'][0]['setups'][0]['rank_position'],30)
        self.assertEqual(result['ranked'][0]['setup']['status'],'strong_await_pullback')
        self.assertEqual(result['ranked'][0]['setup']['rank_position'],1)
        self.assertIn('score_components',server.evidence_csv(rows))
    def test_all_ranked_export_unlimited_and_qualified_only(self):
        import csv, io
        rows=[]
        for i in range(35):
            setup=dict(status='strong_near_support' if i%2 else 'strong_await_pullback',
                lower_wick_pct=50+i*.5,close_position=.8,setup='test')
            rows.append(dict(symbol=f'Q{i}',company='Example, Inc.',venue='NYSE',code=f'Q{i}',status='evaluated',setups=[setup]))
        rows.append(dict(rows[5],venue='NASDAQ',symbol='q5'))
        for status in ('moderate_rejection','developing_support','unverified_support','no_setup'):
            rows.append(dict(symbol=status,company='Excluded',venue='NYSE',code=status,status='evaluated',setups=[dict(status=status,setup='test')]))
        rows.append(dict(rows[0],symbol='UNAVAILABLE',code='UNAVAILABLE',status='unavailable'))
        reader=csv.DictReader(io.StringIO(server.all_ranked_csv(rows)))
        self.assertEqual(reader.fieldnames,['ticker','stock name','ranking number'])
        data=list(reader)
        self.assertEqual(len(data),35)
        self.assertEqual([int(r['ranking number']) for r in data],list(range(1,36)))
        self.assertEqual([r['ticker'].upper() for r in data],[f'Q{i}' for i in range(34,-1,-1)])
        self.assertTrue(all(r['stock name']=='Example, Inc.' for r in data))
        result=server.response_data({'rows':rows})
        self.assertEqual([r['ticker'] for r in data[:20]],[x['listing']['symbol'] for x in result['ranked']])
        self.assertEqual(len(data),result['distinct_strong_count'])
        self.assertEqual(server.all_ranked_csv([]),'ticker,stock name,ranking number\r\n')
        self.assertIn("'=FORMULA",server.all_ranked_csv([dict(rows[0],company='=FORMULA')]))
    def test_sector_focus_uses_qualified_breadth_and_same_session(self):
        from research import sector_focus
        rows=[]
        for g in ('Semiconductors','Capital Markets','Biotechnology','Aerospace & Defense','Restaurants'):
            for i in range(6):
                rows.append(dict(symbol=g+str(i),venue='NASDAQ',code=g+str(i),groups=[g],status='evaluated',market_cutoff='2026-12-16',
                    daily_change_pct=3 if g=='Semiconductors' else 1,setups=[dict(status='strong_near_support' if i<2 else 'no_setup')]))
        rows.extend([dict(rows[0],symbol='OLD',market_cutoff='2026-12-15'),dict(rows[0],venue='LSE',symbol='FOREIGN'),dict(rows[0],symbol='AMBIG',groups=['Semiconductors','Capital Markets']),dict(rows[0],venue='NYSE')])
        out=sector_focus(rows)
        self.assertEqual(len(out),4)
        self.assertEqual(out[0]['etf'],'XLK')
        self.assertEqual(out[0]['evaluated'],6)
        self.assertEqual(out[0]['score'],100)
        self.assertEqual([s['rank'] for s in out],[1,2,3,4])
        self.assertEqual(sector_focus(rows[:4]),[])
        self.assertEqual(sector_focus([]),[])
        self.assertEqual(server.response_data({'rows':[]})['sector_focus'],[])
    def test_daily_provider_and_single_setup(self):
        rows=history('APLD')
        days=[b[0] for b in rows]
        row=dict(symbol='TEST',company='Example',venue='NASDAQ',code='TEST',instrument='Stock',groups=['Group'])
        with patch.object(data,'calendar',return_value=(days[-1],None,days)),patch.object(data,'store') as cache:
            cache.return_value.get.return_value=('Yahoo Finance','USD',rows,'https://example.com','verified cache')
            result=data.evaluate(row,'2026-12-16')
            self.assertEqual(result['status'],'evaluated')
            self.assertEqual(len(result['setups']),1)
            self.assertEqual(result['setups'][0]['timeframe'],'daily')
            self.assertEqual(result['setups'][0]['status'],'strong_await_pullback')
    def test_work_and_controls_do_not_run_weekly(self):
        row=dict(symbol='TEST',company='Example',venue='NYSE',code='TEST',groups=['Group'])
        result=dict(row,status='evaluated',setups=[discover(history('APLD'))])
        old=server.snapshot()
        try:
            server.state.clear();server.state.update(running=True,rows=[],done=0,total=1)
            server.cancel.clear()
            with patch.object(server,'benchmark',return_value={}),patch.object(server,'evaluate',return_value=result) as evaluate,patch.object(server,'saved') as saved:
                server.work('2026-12-16',[row])
                evaluate.assert_called_once_with(row,'2026-12-16',{})
                self.assertEqual(server.state['done'],1)
                self.assertFalse(server.state['running'])
                self.assertFalse(server.state['partial'])
                saved.assert_called_once()
        finally:
            server.state.clear();server.state.update(old);server.cancel.clear()
if __name__=='__main__':unittest.main()
