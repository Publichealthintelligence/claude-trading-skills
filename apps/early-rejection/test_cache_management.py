import json,sqlite3,tempfile,unittest,zlib
from pathlib import Path
from unittest.mock import patch
from datetime import date,timedelta
from research_cache import DailyMarketStore,clear_market_cache,cache_status,RETAIN_SESSIONS
import research_server as server

class CacheManagementTests(unittest.TestCase):
    def test_clear_only_market_and_preserve_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=DailyMarketStore(Path(tmp)/'test.sqlite3')
            with db.connect() as c:
                c.execute('CREATE TABLE weekly_a1_v1_saved (id INTEGER PRIMARY KEY,payload TEXT)')
                c.execute("INSERT INTO weekly_a1_v1_saved VALUES(1,'archive')")
            with patch.object(server,'store',return_value=db):
                server.saved({'rows':[{'symbol':'TEST'}]})
                db.save(('NASDAQ','TEST','Yahoo Finance'),'2026-12-16','USD','https://example.com',1,1,[('2026-12-16',1,2,1,2,100)])
                self.assertEqual(cache_status(db.path)['cached_listings'],1)
                r=clear_market_cache(db.path)
                self.assertEqual(r['cached_listings'],0)
                self.assertEqual(r['removed'],1)
                self.assertEqual(server.saved()['rows'][0]['symbol'],'TEST')
                with db.connect() as c:self.assertEqual(c.execute('SELECT payload FROM weekly_a1_v1_saved').fetchone()[0],'archive')
    def test_bounded_and_cache_write_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=DailyMarketStore(Path(tmp)/'test.sqlite3')
            rows=[((date(2025,1,1)+timedelta(days=i)).isoformat(),10,11,9,10,100) for i in range(300)]
            k=('NASDAQ','TEST','Yahoo Finance')
            db.save_daily(k,rows[-1][0],'USD','https://example.com',1,1,rows,'full download')
            self.assertEqual(len(db.get_saved(k)[-1]),RETAIN_SESSIONS)
            with patch('market_store.MarketStore.save',side_effect=sqlite3.OperationalError('database or disk is full')):
                self.assertIn('cache write unavailable',db.save_daily(k,rows[-1][0],'USD','https://example.com',1,1,rows,'full download'))
    def test_old_json_and_new_compressed_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=DailyMarketStore(Path(tmp)/'test.sqlite3')
            with patch.object(server,'store',return_value=db):
                server.saved({'rows':[]})
                with db.connect() as c:
                    self.assertIsInstance(c.execute('SELECT payload FROM daily_research_v2_saved').fetchone()[0],bytes)
                    c.execute('UPDATE daily_research_v2_saved SET payload=?',(json.dumps({'rows':[1]}),))
                self.assertEqual(server.saved(),{'rows':[1]})
    def test_compaction_failure_reuses_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=DailyMarketStore(Path(tmp)/'test.sqlite3')
            db.save(('NASDAQ','TEST','Yahoo Finance'),'2026-12-16','USD','https://example.com',1,1,[('2026-12-16',1,2,1,2,100)])
            with patch('research_cache.tempfile.mkstemp',side_effect=OSError('no space')):
                r=clear_market_cache(db.path)
            self.assertFalse(r['compacted']);self.assertEqual(r['cached_listings'],0)
    def test_missing_cache_and_no_market_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'absent'/'test.sqlite3'
            self.assertEqual(cache_status(path)['cached_listings'],0)
            self.assertEqual(clear_market_cache(path)['removed'],0)
            path.parent.mkdir()
            with sqlite3.connect(path) as c:
                c.execute('CREATE TABLE saved_results(payload TEXT)')
                c.execute("INSERT INTO saved_results VALUES('preserved')")
            self.assertEqual(clear_market_cache(path)['removed'],0)
            with sqlite3.connect(path) as c:
                self.assertEqual(c.execute('SELECT payload FROM saved_results').fetchone()[0],'preserved')
if __name__=='__main__':unittest.main()
