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
