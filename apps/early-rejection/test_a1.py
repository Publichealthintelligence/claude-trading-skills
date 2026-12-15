import unittest
from datetime import date,timedelta
from a1 import scan,plain,Settings
from dataclasses import replace
from unittest.mock import patch
import tempfile
from pathlib import Path
import server
from market_store import MarketStore

def example():
    # Prior external high 110, protected low 90, impulse high 130, retest 101 (72.5%).
    shapes=[(101,104,98,102,100)]*20
    shapes += [(103,106,100,105,100),(105,108,104,107,100),(107,110,105,109,100),
               (108,109,103,104,100),(104,105,98,99,100),(99,100,94,95,100),
               (94,95,90,92,100),(92,99,91,98,100),(98,105,97,104,100),
               (104,110,103,109,100),(109,116,108,114,100),(114,124,112,122,100),
               (122,130,120,128,100),(128,129,117,119,100),(119,120,108,109,100),
               (109,110,103,104,100),(103,106,101,105,200)]
    return [((date(2025,1,3)+timedelta(weeks=i)).isoformat(),*x) for i,x in enumerate(shapes)]
class A1Tests(unittest.TestCase):
    def test_preferred_zone(self):
        r=scan(plain(example()));self.assertEqual(r['status'],'research_candidate',r)
        self.assertAlmostEqual(r['retracement_pct'],72.5)
        self.assertEqual(r['external_high'],110);self.assertEqual(r['bos_close'],114)
        self.assertEqual(r['protected_low'],90);self.assertEqual(r['impulse_high'],130)
        self.assertEqual(r['fib_zone'],'preferred');self.assertEqual(r['candidate_lifecycle'],'volume_confirmed')
    def test_wick_only_bos(self):
        rows=example()
        for i in range(30,len(rows)-1):
            d,o,h,l,c,v=rows[i];rows[i]=(d,min(o,109),h,min(l,109),109,v)
        self.assertNotEqual(scan(plain(rows))['status'],'research_candidate')
    def test_red_week_watchlist(self):
        rows=example();d,*_=rows[-1];rows[-1]=(d,105,106,101,103,200)
        self.assertEqual(scan(plain(rows))['status'],'awaiting_rejection')
    def test_deep_zone(self):
        rows=example();d,*_=rows[-1];rows[-1]=(d,100,104,98,102.8,200)
        r=scan(plain(rows));self.assertEqual(r['status'],'research_candidate',r);self.assertEqual(r['fib_zone'],'extended')
    def test_beyond_88(self):
        rows=example();d,*_=rows[-1];rows[-1]=(d,95,101,94,99,200)
        self.assertEqual(scan(plain(rows))['status'],'no_setup')
    def test_protected_low_broken(self):
        rows=example();d,*_=rows[-1];rows[-1]=(d,97,105,89,104,200)
        self.assertEqual(scan(plain(rows))['status'],'no_setup')
    def test_extended_after_rejection(self):
        rows=example();rows.append(('2025-10-01',106,120,105,118,200))
        self.assertEqual(scan(plain(rows))['status'],'no_setup')
    def test_prior_low_not_fresh(self):
        rows=example();d,*_=rows[-3];rows[-3]=(d,119,120,100,109,100)
        self.assertNotEqual(scan(plain(rows))['status'],'research_candidate')
    def test_developing_volume(self):
        groups=plain(example())
        for g in groups[:-1]:
            d,o,h,l,c,v=g['bar'];g['days']=tuple((d,o,h,l,c,v/5) for _ in range(5))
        groups[-1]['developing']=True
        r=scan(groups);self.assertTrue(r['developing']);self.assertAlmostEqual(r['volume_ratio'],10)
    def test_wrb_reference_replay(self):
        # Yahoo Finance weekly aggregates, observed 15 Dec 2026; rounded to cents.
        rows=[["2026-01-02",70.75,71.16,68.91,69.36,10950100],["2026-01-09",68.81,71.08,68.03,68.44,12749600],["2026-01-16",68.63,69.78,67.57,67.88,11269100],["2026-01-23",66.73,68.32,66.5,67.12,11374900],["2026-01-30",67.69,69.92,65.02,68.58,14957800],["2026-02-06",68.54,71.9,67.25,70.41,9912600],["2026-02-13",70.49,73.07,68.37,69.7,10884400],["2026-02-20",70.64,72.06,69.9,71.08,8331600],["2026-02-27",71.54,72.37,69.95,71.7,11808400],["2026-03-06",71.53,73.42,68.41,69.92,9697200],["2026-03-13",69.62,69.75,66.96,68.76,7938400],["2026-03-20",69.02,69.34,65.68,65.74,15975800],["2026-03-27",66.68,66.7,63.68,64.74,10678800],["2026-04-02",65.31,67.18,64.99,65.99,8865400],["2026-04-10",65.72,67.91,65.31,65.7,7627500],["2026-04-17",65.67,67.12,65.48,66.83,9614600],["2026-04-24",66.9,68.72,65.08,66.53,14865000],["2026-05-01",65.5,67.93,65.46,66.38,10958200],["2026-05-08",66.02,67.23,65.57,65.68,7637800],["2026-05-15",66.02,67.16,65.07,66.45,8564500],["2026-05-22",66.49,69.1,66.27,67.54,9620300],["2026-05-29",67.44,67.8,63.35,63.54,14220900],["2026-06-05",63.2,68.79,62.87,68.57,11479800],["2026-06-12",67.8,68.77,66.63,68.27,10309300],["2026-06-18",68.16,68.94,67,67.18,9191400],["2026-06-26",67.28,71.36,67,71.27,12086200],["2026-07-02",70.98,72.31,69.93,72.08,6826600],["2026-07-10",72,73.08,70.45,72.19,9094100],["2026-07-17",72.74,73.9,68.56,71.61,11315500],["2026-07-24",71.87,75.7,71.41,75.46,11879400],["2026-07-31",75.06,77.45,72.26,72.54,7982300],["2026-08-07",72.45,73.43,70.5,71.6,10536900],["2026-08-14",70.97,71.19,69.31,70.51,6501000],["2026-08-21",70.2,71.38,68.49,68.6,7900200],["2026-08-28",69.03,70.22,67.6,68.44,6917600],["2026-09-04",68.34,69.85,67.36,69.14,9455300],["2026-09-11",68.73,70.97,68.22,69.9,13830200],["2026-09-18",70.83,71.46,69.15,69.99,34965800],["2026-09-25",69.76,70.08,66.32,66.82,15282600],["2026-10-02",66.71,69.32,66.26,68.98,11524600],["2026-10-09",68.87,72.57,68.68,71.91,11619600],["2026-10-16",72.34,75.83,72.34,75.42,10431800]]
        self.assertEqual(scan(plain(rows[:39]))['status'],'awaiting_rejection')
        r=scan(plain(rows[:40]));self.assertEqual(r['status'],'research_candidate',r)
        self.assertEqual(r['bos_date'],'2026-07-24');self.assertEqual(r['protected_low'],62.87)
        self.assertAlmostEqual(r['retracement_pct'],76.74897,places=3)
        self.assertEqual(scan(plain(rows))['status'],'no_setup')
    def test_missing_data(self):
        self.assertEqual(scan(plain(example()[:10]))['status'],'unavailable')
    def test_exports_and_previous_saved_table(self):
        r=scan(plain(example()));row=dict(symbol='TEST',company='Example',venue='NYSE',setups=[r],latest_close=105)
        self.assertIn('Fibonacci 88',server.csv_report([row]))
        self.assertIn('A1 weekly',server.compact_csv([row]))
        with tempfile.TemporaryDirectory() as tmp:
            db=MarketStore(Path(tmp)/'ohlcv.sqlite3')
            with db.connect() as con:
                con.execute('CREATE TABLE early_rejection_v1_saved (id INTEGER PRIMARY KEY,payload TEXT NOT NULL)')
                con.execute("INSERT INTO early_rejection_v1_saved VALUES (1,'old')")
            with patch.object(server,'store',return_value=db):
                server.saved({'rows':[],'running':False})
                with db.connect() as con:self.assertEqual(con.execute('SELECT payload FROM early_rejection_v1_saved').fetchone()[0],'old')
if __name__=='__main__':unittest.main()
