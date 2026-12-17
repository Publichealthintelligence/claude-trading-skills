import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
from research import discover
from research_examples import history
import research_server as server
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
if __name__=='__main__':unittest.main()
