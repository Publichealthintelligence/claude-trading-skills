"""Bounded daily-only cache. Legacy scanners and saved result tables are not modified."""
import json
import zlib
import logging
import os
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from datetime import date, timedelta

import feeds
from market_store import MarketStore, OVERLAP, SAME_SESSION_TTL, FULL_REFRESH_SECONDS

RETAIN_SESSIONS = 253
RETRIEVAL_DAYS = 420
# Leave logical space for SQLite transactions and compressed scan reports.
RESERVE_BYTES = 16 * 1024 * 1024
MAX_CACHE_BYTES = 55 * 1024 * 1024

def _checkpoint(db):
    busy,_,_=db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()
    if busy:raise RuntimeError('Cache database is busy')

def _usage(db, path):
    page=db.execute('PRAGMA page_size').fetchone()[0]
    free=db.execute('PRAGMA freelist_count').fetchone()[0]*page
    count,bytes_used=db.execute('SELECT COUNT(*),COALESCE(SUM(length(payload)),0) FROM snapshots').fetchone()
    fs=shutil.disk_usage(path.parent)
    return dict(cached_listings=count,market_payload_bytes=bytes_used,reusable_database_bytes=free,
                storage_total_bytes=fs.total,storage_used_bytes=fs.used,storage_free_bytes=fs.free,
                retention_sessions=RETAIN_SESSIONS,retrieval_days=RETRIEVAL_DAYS,
                cache_budget_bytes=MAX_CACHE_BYTES,reserve_bytes=RESERVE_BYTES)

def cache_status(path):
    path=Path(path)
    directory=next(p for p in (path.parent,*path.parent.parents) if p.exists())
    fs=shutil.disk_usage(directory)
    if not path.exists():
        return dict(cached_listings=0,market_payload_bytes=0,reusable_database_bytes=0,storage_total_bytes=fs.total,storage_used_bytes=fs.used,storage_free_bytes=fs.free,retention_sessions=RETAIN_SESSIONS,retrieval_days=RETRIEVAL_DAYS,cache_budget_bytes=MAX_CACHE_BYTES,reserve_bytes=RESERVE_BYTES)
    with closing(sqlite3.connect(path,timeout=30)) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='snapshots'").fetchone() is None:
            page=db.execute('PRAGMA page_size').fetchone()[0]
            return dict(cached_listings=0,market_payload_bytes=0,reusable_database_bytes=db.execute('PRAGMA freelist_count').fetchone()[0]*page,storage_total_bytes=fs.total,storage_used_bytes=fs.used,storage_free_bytes=fs.free,retention_sessions=RETAIN_SESSIONS,retrieval_days=RETRIEVAL_DAYS,cache_budget_bytes=MAX_CACHE_BYTES,reserve_bytes=RESERVE_BYTES)
        return _usage(db,path)

def clear_market_cache(path):
    """Delete only the regenerable market snapshots. Commit small batches even on a full disk.
    Reuse freed pages if an atomic same-filesystem compaction cannot fit.
    Caller must hold the idle scanner lock; no other DB connections may be open.
    """
    path=Path(path)
    if not path.exists():return dict(cache_status(path),cleared=True,removed=0,compacted=False)
    before=cache_status(path)
    if not before['cached_listings'] and not before['reusable_database_bytes']:
        return dict(before,cleared=True,removed=0,compacted=False)
    if not before['cached_listings']:
        with closing(sqlite3.connect(path,timeout=30)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='snapshots'").fetchone() is None:
                return dict(before,cleared=True,removed=0,compacted=False)
    with closing(sqlite3.connect(path,timeout=30)) as db:
        _checkpoint(db)
        # One row per transaction keeps WAL growth bounded with almost no disk headroom.
        while True:
            row=db.execute('SELECT rowid FROM snapshots LIMIT 1').fetchone()
            if row is None:break
            with db:db.execute('DELETE FROM snapshots WHERE rowid=?',row)
            _checkpoint(db)
        if db.execute('SELECT COUNT(*) FROM snapshots').fetchone()[0]!=0:raise RuntimeError('Cache not empty')
        # Checkpoint and leave DELETE mode before replacing a standalone SQLite file.
        _checkpoint(db)
        mode=db.execute('PRAGMA journal_mode=DELETE').fetchone()[0]
        if mode!='delete':raise RuntimeError('Unable to isolate cache database')
    compacted=False
    tmp=None
    try:
        # VACUUM INTO on the same filesystem, then atomic replace only after integrity check.
        # If the volume cannot hold even the compact copy, original retained with reusable pages.
        fd,tmp=tempfile.mkstemp(prefix='.scanner-compact-',suffix='.sqlite3',dir=path.parent)
        os.close(fd)
        with closing(sqlite3.connect(path,timeout=30)) as src:
            src.execute('VACUUM INTO ?', (tmp,))
        with closing(sqlite3.connect(tmp)) as check:
            if check.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise RuntimeError('Compaction integrity check failed')
            if check.execute('SELECT COUNT(*) FROM snapshots').fetchone()[0]!=0:raise RuntimeError('Compacted cache not empty')
        with open(tmp,'rb') as f:os.fsync(f.fileno())
        os.replace(tmp,path)
        tmp=None
        directory=os.open(path.parent,os.O_RDONLY)
        try:os.fsync(directory)
        finally:os.close(directory)
        compacted=True
    except (OSError,sqlite3.Error,RuntimeError):
        logging.warning('Physical compaction unavailable; cleared pages remain reusable',exc_info=True)
    finally:
        if tmp:
            for name in (tmp,tmp+'-journal',tmp+'-wal',tmp+'-shm'):
                try:os.unlink(name)
                except FileNotFoundError:pass
    return dict(cache_status(path),cleared=True,removed=before['cached_listings'],compacted=compacted)

class DailyMarketStore(MarketStore):
    """Keep only the exact daily observation window; cache failure never discards verified data."""
    def __init__(self,path,**kwargs):
        super().__init__(path,**kwargs)
        import threading
        self.write_lock=threading.Lock()
    def clean(self,records,cutoff,sessions,ends):
        # Daily history need not begin on a Monday; do not trim its first partial week.
        valid_dates=[r[0] for r in records if r[0]<=cutoff]
        if valid_dates:
            sessions=[d for d in sessions if d>=min(valid_dates)]
        return super().clean(records,cutoff,sessions,ends)
    def clean_snapshot(self,records,cutoff,sessions,ends):
        first=(date.fromisoformat(cutoff)-timedelta(days=RETRIEVAL_DAYS)).isoformat()
        return self.clean([r for r in records if first<=r[0]<=cutoff],cutoff,sessions,ends)
    def save_daily(self,key,cutoff,currency,url,now,full_refresh,records,access):
        rows=records[-RETAIN_SESSIONS:]
        payload_size=len(zlib.compress(json.dumps(rows,separators=(',',':'),allow_nan=False).encode()))
        with self.write_lock:
            try:
                with self.connect() as db:
                    info=_usage(db,self.path)
                    # Do not grow into reserved report capacity; old archived cache can be cleared from UI.
                    old=db.execute('SELECT length(payload) FROM snapshots WHERE venue=? AND code=? AND provider=?',key).fetchone()
                    old_size=old[0] if old else 0
                    growth=max(0,payload_size-old_size)
                    if (info['storage_free_bytes']<512*1024 or
                            info['storage_free_bytes']+info['reusable_database_bytes']-growth<RESERVE_BYTES or
                            info['market_payload_bytes']-old_size+payload_size>MAX_CACHE_BYTES):
                        return access+'; cache capacity limited'
                super().save(key,cutoff,currency,url,now,full_refresh,rows)
            except (OSError,sqlite3.Error):
                logging.warning('Market cache write unavailable; using verified data without saving',exc_info=True)
                return access+'; cache write unavailable'
        return access
    def get(self, provider, venue, code, cutoff, *, volume=False, history_days=366, completed_daily=False):
        key = (venue, code, provider)
        gate = self.gates[provider]
        with self.locks[hash(key) % len(self.locks)]:
            _, ends, sessions = self.calendar(venue, cutoff, completed_daily)
            now = self.clock()
            old = self.get_saved(key)
            if old: old = (*old[:-1], old[-1][-RETAIN_SESSIONS:])
            def result(currency, url, rows, access):
                rows = rows[-RETAIN_SESSIONS:]
                if provider == 'Yahoo Finance':
                    start = (date.fromisoformat(cutoff) - timedelta(days=history_days-2)).isoformat()
                    rows = [r for r in rows if r[0] >= start]
                return provider, currency, [r if volume else r[:5] for r in rows], url, access

            if old and old[0] == cutoff and 0 <= now-old[3] < SAME_SESSION_TTL:
                try:
                    rows = self.clean(old[5], cutoff, sessions, ends)
                    return result(old[1],old[2],rows,'verified cache')
                except feeds.FeedError:
                    pass

            def full():
                if provider == 'Yahoo Finance':
                    return gate.call(lambda: feeds.yahoo(venue, code, cutoff, volume=True, history_days=RETRIEVAL_DAYS))
                return gate.call(lambda: feeds.stock_analysis(venue, code, volume=True))

            # Never mix sources, or reuse cached future observations in a historical scan.
            incremental = (provider == 'Yahoo Finance' and old and old[0] <= cutoff
                           and 0 <= now-old[4] < FULL_REFRESH_SECONDS
                           and (date.fromisoformat(cutoff)-date.fromisoformat(old[0])).days <= 30)
            access = 'full download'
            full_time = now
            if incremental:
                start = (date.fromisoformat(old[0])-timedelta(days=OVERLAP)).isoformat()
                _, currency, new, url = gate.call(lambda: feeds.yahoo(
                    venue, code, cutoff, volume=True, history_days=RETRIEVAL_DAYS, start_day=start))
                before = {r[0]: r for r in old[5]}
                after = {r[0]: r for r in new if r[0] <= cutoff}
                common = before.keys() & after.keys()
                def same(a,b):
                    try:
                        return all(abs(float(x)-float(y)) <= max(1e-7,abs(float(x))*1e-6)
                                   for x,y in zip(a[1:5],b[1:5]))
                    except (ValueError,TypeError):
                        return False
                if currency == old[1] and common and all(same(before[d],after[d]) for d in common):
                    # Replace all overlap sessions; missing new observations must not be masked.
                    merged = [r for r in old[5] if r[0] < start] + list(after.values())
                    try:
                        rows = self.clean(merged,cutoff,sessions,ends)
                        full_time, access = old[4], 'incremental update'
                    except feeds.FeedError:
                        _,currency,new,url = full()
                        rows = self.clean_snapshot(new,cutoff,sessions,ends)
                else:
                    # Price revisions and splits invalidate the earlier snapshot.
                    _,currency,new,url = full()
                    rows = self.clean_snapshot(new,cutoff,sessions,ends)
            else:
                _,currency,new,url = full()
                rows = self.clean_snapshot(new,cutoff,sessions,ends)
            if currency not in feeds.FLOORS:
                raise feeds.FeedError('unresolved currency', f'Unsupported currency {currency!r}')
            access = self.save_daily(key,cutoff,currency,url,now,full_time,rows,access)
            return result(currency,url,rows,access)

