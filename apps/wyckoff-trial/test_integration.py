import unittest, tempfile, sqlite3
from pathlib import Path
from unittest.mock import patch
from data import universe
from market_store import MarketStore
import server
class Integration(unittest.TestCase):
    def test_original_universe(self):
        listings=universe()
        self.assertEqual(len(listings),2189)
        self.assertTrue(any(r['symbol']=='NVDA' for r in listings))
    def test_preserve_previous_saved_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=MarketStore(Path(tmp)/'ohlcv.sqlite3')
            with db.connect() as con:
                con.execute('CREATE TABLE saved_scan (id INTEGER PRIMARY KEY,payload TEXT NOT NULL)')
                con.execute("INSERT INTO saved_scan VALUES (1,'original')")
            with patch.object(server,'store',return_value=db):
                server.saved({'rows':[],'running':False})
                self.assertEqual(server.saved()['rows'],[])
                with db.connect() as con:
                    self.assertEqual(con.execute('SELECT payload FROM saved_scan').fetchone()[0],'original')
    def test_csv_header_and_no_invalidated_candidate(self):
        self.assertEqual(len(server.csv_report([{'setups':[{'status':'invalidated'}]}]).splitlines()),1)
if __name__=='__main__': unittest.main()
