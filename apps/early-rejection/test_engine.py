import unittest
from datetime import date,timedelta
from dataclasses import replace
from engine import scan,plain,aggregate,Settings,volume_metrics,structural_context,contextualize
from unittest.mock import patch
from data import universe,relative_context
from market_store import MarketStore
import tempfile
from pathlib import Path
import server

def series():
    shapes=[(106,108,105,107,100)]*5+[(103,104,100,102,100),(103,105,102,104,100),(104,107,103,106,100),(106,109,105,108,100)]+[(108,109,107,108.5,100)]*6+[(107,108,104,105,100),(104,105,102,103,90),(102.5,103,100.4,101,80),(100.9,102.5,100.2,102,220)]
    return [((date(2026,1,1)+timedelta(days=i)).isoformat(),*x) for i,x in enumerate(shapes)]
def evaluate(rows): return scan(plain(rows),'daily',rows)
class EngineTests(unittest.TestCase):
    def test_first_green(self):
        result=evaluate(series())
        self.assertEqual(result['status'],'research_candidate',result)
        self.assertEqual(result['candidate_lifecycle'],'volume_confirmed')
        self.assertEqual(result['support'],100)
        self.assertEqual(result['origin_low'],100.2)
        self.assertEqual(result['red_count'],3)
    def test_no_future_confirmation(self):
        rows=series()
        self.assertEqual(evaluate(rows[:-1])['status'],'no_setup')
        self.assertEqual(evaluate(rows)['status'],'research_candidate')
    def test_outer_zone_touch_precedes_fresh_low(self):
        rows=series();x=rows[-3];rows[-3]=(x[0],103.8,104.5,101.4,102.8,90)
        result=evaluate(rows)
        self.assertEqual(result['status'],'research_candidate',result)
        self.assertEqual(result['origin_low'],100.2)
    def test_old_low_not_renamed(self):
        rows=series();x=rows[-3];rows[-3]=(x[0],103.8,104.5,99.9,102.8,90)
        self.assertEqual(evaluate(rows)['status'],'no_setup')
    def test_extended(self):
        rows=series()+[('2026-01-20',102,110,101,109,300)]
        self.assertEqual(evaluate(rows)['status'],'no_setup')
    def test_rally_then_return(self):
        rows=series()+[('2026-01-20',102,108,101,102,300)]
        self.assertEqual(evaluate(rows)['status'],'no_setup')
    def test_missing_volume(self):
        rows=series();rows[-1]=(*rows[-1][:-1],None)
        self.assertEqual(evaluate(rows)['status'],'unavailable')
    def test_first_green_weak_volume(self):
        rows=series();rows[-1]=(*rows[-1][:-1],85)
        self.assertEqual(evaluate(rows)['status'],'awaiting_volume')
    def test_follow_through(self):
        rows=series();rows[-1]=(*rows[-1][:-1],100)
        rows.append(('2026-01-20',102,103,101.5,102.8,250))
        result=evaluate(rows)
        self.assertEqual(result['status'],'research_candidate',result)
        self.assertEqual(result['candidate_lifecycle'],'volume_confirmed')
        self.assertEqual(result['confirmation_date'],rows[-2][0])
        self.assertEqual(result['follow_through_volume']['date'],rows[-1][0])
    def test_broken_prior_support(self):
        rows=series();x=rows[10];rows[10]=(x[0],100,109,95,96,100)
        self.assertNotEqual(evaluate(rows)['status'],'research_candidate')
    def test_comparable_partial_volume(self):
        groups=[]
        for k in range(5):
            days=tuple((f'd{k}-{j}',1,2,1,2,100) for j in range(5))
            groups.append(dict(days=days,bar=(f'd{k}',1,2,1,2,500),developing=False))
        groups.append(dict(days=(('current',1,2,1,2,180),),bar=('current',1,2,1,2,180),developing=True))
        ratio,change,n=volume_metrics(groups,5,Settings())
        self.assertAlmostEqual(ratio,1.8);self.assertAlmostEqual(change,.8);self.assertEqual(n,5)
    def test_developing_week_not_dropped(self):
        rows=[('2026-12-14',100,103,99,102,200)]
        groups=aggregate(rows,'weekly',['2026-12-14'],lambda _: '2026-12-15')
        self.assertTrue(groups[0]['developing'])
        self.assertEqual(groups[0]['bar'],rows[0])
    def test_partial_month(self):
        rows=[('2026-12-01',100,103,99,102,200)]
        self.assertTrue(aggregate(rows,'monthly',['2026-12-01'],lambda _: '2026-12-02')[0]['developing'])
    def test_universe_and_old_saved_data(self):
        self.assertEqual(len(universe()),2189)
        with tempfile.TemporaryDirectory() as tmp:
            db=MarketStore(Path(tmp)/'ohlcv.sqlite3')
            with db.connect() as con:
                con.execute('CREATE TABLE wyckoff_trial_saved (id INTEGER PRIMARY KEY,payload TEXT NOT NULL)')
                con.execute("INSERT INTO wyckoff_trial_saved VALUES (1,'old')")
            with patch.object(server,'store',return_value=db):
                server.saved({'rows':[],'running':False})
                self.assertEqual(server.saved()['rows'],[])
                with db.connect() as con: self.assertEqual(con.execute('SELECT payload FROM wyckoff_trial_saved').fetchone()[0],'old')
    def test_csv_evidence(self):
        s=evaluate(series())
        row=dict(symbol='TEST',company='Example',venue='NYSE',setups=[s],latest_close=102)
        text=server.csv_report([row])
        self.assertIn('origin low',text);self.assertIn('First green support rejection',text)
        self.assertEqual(len(server.csv_report([{'setups':[{'status':'no_setup'}]}]).splitlines()),1)
    def test_sbux_structural_extension(self):
        weekly=plain([(f'week{i}',lo+1,hi,lo,min(hi,lo+2),1000) for i,(lo,hi) in enumerate([(92,99),(87.35,96.73),(90.52,97.98),(96.66,102.2),(101.04,106.25),(102.29,111.5),(106.28,110.55),(102.68,110.15),(104.39,109.29),(107.98,112.12),(102.5,111.1),(102.72,104.87)])])
        ctx=structural_context(weekly,104.43)
        self.assertEqual(ctx['status'],'extended')
        signal=dict(timeframe='daily',status='research_candidate')
        self.assertEqual(contextualize(signal,ctx)['status'],'extended_context')
        self.assertEqual(contextualize(signal,structural_context(weekly,90))['status'],'research_candidate')
    def test_context_missing_not_qualified(self):
        self.assertEqual(contextualize(dict(timeframe='daily',status='research_candidate'),{'status':'unavailable'})['status'],'context_unavailable')
    def test_spy_optional(self):
        self.assertEqual(relative_context({'venue':'NYSE'},series(),{}),{'status':'unavailable'})
if __name__=='__main__': unittest.main()
