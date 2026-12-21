import sqlite3
import tempfile
import unittest
from pathlib import Path
from datetime import date, timedelta
from urllib.error import HTTPError, URLError
from unittest.mock import patch
import feeds
from market_store import Gate, MarketStore, coverage

YAHOO = 'Yahoo Finance'

class CacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)/'ohlcv.sqlite3'
        self.now = 100000.0
        self.store = MarketStore(self.path, clock=lambda:self.now, yahoo_gate=Gate(interval=0))
        self.cutoff = '2026-12-04'
        self.next_cutoff = '2026-12-11'

    def records(self, cutoff, price=100):
        _, _, days = feeds.exchange_sessions('NYSE', cutoff, history_days=1500)
        return [[d,price,price+2,price-2,price,1000] for d in days[-800:]]

    def provider(self, venue, code, cutoff, *, volume, history_days, start_day=None):
        records = self.records(cutoff)
        return YAHOO,'USD',[r for r in records if not start_day or r[0]>=start_day],'https://example.test/chart'

    def test_two_consumers_reuse_same_persisted_snapshot(self):
        with patch.object(feeds,'yahoo',side_effect=self.provider) as download:
            short=self.store.get(YAHOO,'NYSE','ABC',self.cutoff)
            long=self.store.get(YAHOO,'NYSE','ABC',self.cutoff,volume=True,history_days=1461)
            reopened=MarketStore(self.path,clock=lambda:self.now)
            again=reopened.get(YAHOO,'NYSE','ABC',self.cutoff,volume=True,history_days=1461)
            self.assertEqual(download.call_count,1)
        self.assertEqual(short[-1],'full download')
        self.assertEqual(long[-1],'verified cache')
        self.assertEqual(long[2],again[2])
        self.assertEqual(short[2][-1],long[2][-1][:5])
        self.assertLess(len(short[2]),len(long[2]))

    def test_new_friday_incremental_and_correction_requires_full_fetch(self):
        with patch.object(feeds,'yahoo',side_effect=self.provider) as download:
            self.store.get(YAHOO,'NYSE','ABC',self.cutoff)
            self.now+=3600
            result=self.store.get(YAHOO,'NYSE','ABC',self.next_cutoff,volume=True)
            self.assertEqual(result[-1],'incremental update')
            self.assertEqual(result[2][-1][0],self.next_cutoff)
            self.assertTrue(download.call_args.kwargs.get('start_day'))
        self.now+=7*3600
        def changed(venue,code,cutoff,*,volume,history_days,start_day=None):
            records=self.records(cutoff,price=50)
            return YAHOO,'USD',[r for r in records if not start_day or r[0]>=start_day],'https://example.test/chart'
        with patch.object(feeds,'yahoo',side_effect=changed) as download:
            updated=self.store.get(YAHOO,'NYSE','ABC',self.next_cutoff)
            self.assertEqual(download.call_count,2)
            self.assertEqual(updated[-1],'full download')
            self.assertTrue(all(r[4]==50 for r in updated[2]))

    def test_missing_latest_cannot_reuse_old_snapshot(self):
        with patch.object(feeds,'yahoo',side_effect=self.provider):
            self.store.get(YAHOO,'NYSE','ABC',self.cutoff)
        def stale(*args,**kwargs):
            rows=self.records(self.cutoff)
            return YAHOO,'USD',rows,'https://example.test/chart'
        with patch.object(feeds,'yahoo',side_effect=stale):
            with self.assertRaises(feeds.FeedError) as err:
                self.store.get(YAHOO,'NYSE','ABC',self.next_cutoff)
            self.assertEqual(err.exception.status,'stale data')
        self.assertEqual(self.store.get_saved(('NYSE','ABC',YAHOO))[0],self.cutoff)

    def test_historical_request_does_not_replace_newer_cache(self):
        with patch.object(feeds,'yahoo',side_effect=self.provider) as download:
            self.store.get(YAHOO,'NYSE','ABC',self.next_cutoff)
            historical=self.store.get(YAHOO,'NYSE','ABC',self.cutoff)
            self.assertEqual(download.call_count,2)
            self.assertEqual(historical[2][-1][0],self.cutoff)
        self.assertEqual(self.store.get_saved(('NYSE','ABC',YAHOO))[0],self.next_cutoff)

    def test_missing_middle_session_rejected(self):
        def incomplete(*args,**kwargs):
            rows=self.records(self.cutoff)
            del rows[-10]
            return YAHOO,'USD',rows,'https://example.test/chart'
        with patch.object(feeds,'yahoo',side_effect=incomplete):
            with self.assertRaises(feeds.FeedError):
                self.store.get(YAHOO,'NYSE','ABC',self.cutoff)
        self.assertIsNone(self.store.get_saved(('NYSE','ABC',YAHOO)))

    def test_full_cache_still_returns_verified_market_data(self):
        with patch.object(feeds,'yahoo',side_effect=self.provider), patch.object(self.store,'save',side_effect=sqlite3.OperationalError('database or disk is full')):
            result=self.store.get(YAHOO,'NYSE','ABC',self.cutoff,volume=True)
            self.assertEqual(result[2][-1][0],self.cutoff)
            self.assertIn('cache write unavailable',result[-1])
        with patch.object(feeds,'yahoo',side_effect=self.provider), patch.object(self.store,'get_saved',side_effect=sqlite3.OperationalError('disk I/O error')):
            result=self.store.get(YAHOO,'NYSE','DEF',self.cutoff)
            self.assertEqual(result[2][-1][0],self.cutoff)

    def test_cache_failure_never_accepts_stale_or_malformed_data(self):
        with patch.object(feeds,'yahoo',return_value=(YAHOO,'USD',self.records(self.cutoff),'https://example.test/chart')), patch.object(self.store,'save',side_effect=sqlite3.OperationalError('database or disk is full')):
            with self.assertRaises(feeds.FeedError):
                self.store.get(YAHOO,'NYSE','ABC',self.next_cutoff)

    def test_separate_cache_cleanup_preserves_archived_reports(self):
        with patch.object(feeds,'yahoo',side_effect=self.provider):
            self.store.get(YAHOO,'NYSE','ABC',self.cutoff)
        with self.store.connect() as db:
            db.execute('CREATE TABLE archived_saved (id INTEGER PRIMARY KEY,payload TEXT)')
            db.execute("INSERT INTO archived_saved VALUES (1,'keep me')")
        isolated=MarketStore(self.path,cache_path=Path(self.tmp.name)/'transient.sqlite3',clock=lambda:self.now)
        self.assertEqual(isolated.reclaim_legacy_cache(),1)
        with isolated.connect() as db:
            self.assertEqual(db.execute('SELECT payload FROM archived_saved').fetchone()[0],'keep me')
            self.assertEqual(db.execute('SELECT count(*) FROM snapshots').fetchone()[0],0)
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
        with patch.object(feeds,'yahoo',side_effect=self.provider):
            isolated.get(YAHOO,'NYSE','ABC',self.cutoff)
        self.assertIsNotNone(isolated.get_saved(('NYSE','ABC',YAHOO)))
        with isolated.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM snapshots').fetchone()[0],0)

    def test_offline_compaction_preserves_reports_and_reduces_disk(self):
        with patch.object(feeds,'yahoo',side_effect=self.provider):
            for code in ('ABC','DEF','XYZ'):
                self.store.get(YAHOO,'NYSE',code,self.cutoff)
        with self.store.connect() as db:
            db.execute('CREATE TABLE archived_saved (id INTEGER PRIMARY KEY,payload BLOB)')
            db.execute('INSERT INTO archived_saved VALUES (1,?)',(b'keep the archive',))
        size=self.path.stat().st_size
        isolated=MarketStore(self.path,cache_path=Path(self.tmp.name)/'transient.sqlite3')
        self.assertEqual(isolated.recover_full_legacy_cache(),3)
        self.assertLess(self.path.stat().st_size,size)
        with isolated.connect() as db:
            self.assertEqual(db.execute('SELECT payload FROM archived_saved').fetchone()[0],b'keep the archive')
            self.assertEqual(db.execute('SELECT count(*) FROM snapshots').fetchone()[0],0)
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
        self.assertFalse(self.path.with_name(self.path.name+'.archive-recovery.gz').exists())

    def test_gate_recovers_after_retry_after(self):
        now=[100.]
        gate=Gate(interval=0,clock=lambda:now[0],sleep=lambda x:None)
        def limited():
            raise HTTPError('https://example.test',429,'limited',{'Retry-After':'20'},None)
        with self.assertRaises(feeds.FeedError):
            gate.call(limited)
        with self.assertRaises(feeds.FeedError):
            gate.call(lambda:'unexpected')
        now[0]+=21
        self.assertEqual(gate.call(lambda:'ok'),'ok')

    def test_coverage_accounts_for_all_rows(self):
        result=coverage([dict(status='failed screen',last_candle=self.cutoff,completed_week=self.cutoff,data_access='verified cache'),
                         dict(status='rate limited'),dict(status='excluded instrument')])
        self.assertEqual((result['total'],result['eligible'],result['verified'],result['unverified']),(3,2,1,1))
        self.assertTrue(result['incomplete'])
        self.assertEqual(result['failures'],{'rate limited':1})

if __name__=='__main__':
    unittest.main()
