"""Verified market data cache shared by hosted scans; never cache failed feeds."""
import json
import logging
import gzip
import shutil
import tempfile
import os
import sqlite3
import threading
import time
import zlib
from datetime import date, timedelta
from contextlib import closing, contextmanager
from functools import lru_cache
from pathlib import Path
from urllib.error import HTTPError, URLError

import feeds

HISTORY = 2922
OVERLAP = 21
FULL_REFRESH_SECONDS = 7 * 86400
SAME_SESSION_TTL = 6 * 3600
CACHE_LIMIT_BYTES = 200 * 1024 * 1024

def storage_error(exc):
    """Capacity / availability errors; programming and integrity errors still propagate."""
    return (getattr(exc, "sqlite_errorcode", 0) & 255) in {sqlite3.SQLITE_FULL, sqlite3.SQLITE_IOERR, sqlite3.SQLITE_READONLY, sqlite3.SQLITE_CANTOPEN} or any(
        msg in str(exc).lower() for msg in ("database or disk is full", "disk i/o error", "readonly database", "unable to open database file"))


class Gate:
    """Pace both scans together and respect provider cooldowns."""
    def __init__(self, interval=0.5, clock=time.monotonic, sleep=time.sleep):
        self.interval, self.clock, self.sleep = interval, clock, sleep
        self.lock = threading.Lock()
        self.next_at = self.blocked_until = 0.0

    def call(self, load):
        for attempt in range(2):
            with self.lock:
                now = self.clock()
                if now < self.blocked_until:
                    raise feeds.FeedError('rate limited', 'Provider cooling down; retry in a later pass')
                wait = max(0, self.next_at - now)
                self.next_at = max(now, self.next_at) + self.interval
            if wait:
                self.sleep(wait)
            with self.lock:
                if self.clock() < self.blocked_until:
                    raise feeds.FeedError('rate limited', 'Provider cooling down; request deferred')
            try:
                return load()
            except HTTPError as exc:
                if exc.code == 429:
                    try:
                        delay = float(exc.headers.get('Retry-After', '30'))
                    except (AttributeError, ValueError, TypeError):
                        delay = 30
                    # Honour long retry-after without blocking every worker.
                    delay = max(15, delay)
                    with self.lock:
                        self.blocked_until = max(self.blocked_until, self.clock() + delay)
                    raise feeds.FeedError('rate limited', f'HTTP 429; provider cooldown {delay:g} seconds') from exc
                if exc.code not in (408, 500, 502, 503, 504) or attempt:
                    raise
            except (URLError, TimeoutError, ConnectionError):
                if attempt:
                    raise
            self.sleep(1)
        raise AssertionError('unreachable')


class MarketStore:
    def __init__(self, path, *, clock=time.time, yahoo_gate=None, fallback_gate=None, cache_path=None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path = Path(cache_path) if cache_path else self.path
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_warning = False
        self.cache_ready = False
        self.cache_write_lock = threading.Lock()
        self.clock = clock
        self.gates = {'Yahoo Finance': yahoo_gate or Gate(),
                      'Stock Analysis': fallback_gate or Gate(interval=1)}
        self.locks = [threading.Lock() for _ in range(64)]
        try:
            with self.cache_connect() as db:
                db.execute('PRAGMA journal_mode=WAL')
                db.execute("""CREATE TABLE IF NOT EXISTS snapshots (
                venue TEXT NOT NULL, code TEXT NOT NULL, provider TEXT NOT NULL,
                cutoff TEXT NOT NULL, currency TEXT NOT NULL, source_url TEXT NOT NULL,
                fetched REAL NOT NULL, full_refresh REAL NOT NULL, payload BLOB NOT NULL,
                PRIMARY KEY(venue,code,provider))""")
            self.cache_ready = True
        except sqlite3.OperationalError as exc:
            if not storage_error(exc): raise
            self.warn_cache(exc)

    def warn_cache(self, exc):
        if not self.cache_warning:
            logging.warning("Market cache unavailable; verified downloads remain usable: %s", exc)
            self.cache_warning = True

    @contextmanager
    def cache_connect(self):
        with closing(sqlite3.connect(self.cache_path, timeout=30)) as db, db:
            yield db

    def report_volume_inventory(self):
        """Count filesystem occupancy, without exposing any file contents."""
        root = Path(os.environ.get('RAILWAY_VOLUME_MOUNT_PATH', self.path.parent))
        files = []
        for p in root.rglob('*'):
            if p.is_file() and not p.is_symlink():
                try:
                    files.append((str(p.relative_to(root)),p.stat().st_size))
                except OSError:
                    continue
        return sorted(files, key=lambda x:-x[1])[:30]

    def _fsync_dir(self):
        fd = os.open(self.path.parent, os.O_RDONLY)
        try: os.fsync(fd)
        finally: os.close(fd)

    def _restore_compacted_backup(self, backup):
        """Only called with a complete durable gzip marker, before accepting traffic."""
        with tempfile.TemporaryDirectory(prefix='scanner-recovery-') as tmp:
            candidate=Path(tmp)/'compact.sqlite3'
            with gzip.open(backup,'rb') as src, candidate.open('wb') as dst:
                shutil.copyfileobj(src,dst)
            with closing(sqlite3.connect(candidate)) as db:
                if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
                    raise RuntimeError('Compacted archive integrity check failed')
                if db.execute('SELECT count(*) FROM snapshots').fetchone()[0]!=0:
                    raise RuntimeError('Compacted archive contains legacy cache')
            # The verified, fsynced backup remains on the mounted volume throughout.
            # A crash at any point can resume from it; never discard the only archive.
            for suffix in ('-wal','-shm',''):
                Path(str(self.path)+suffix).unlink(missing_ok=True)
            self._fsync_dir()
            stage=self.path.with_name(self.path.name+'.restore-stage')
            try:
                with candidate.open('rb') as src,stage.open('wb') as dst:
                    shutil.copyfileobj(src,dst); dst.flush(); os.fsync(dst.fileno())
                os.replace(stage,self.path)
                self._fsync_dir()
                with closing(sqlite3.connect(self.path)) as db:
                    if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
                        raise RuntimeError('Restored archive integrity check failed')
                backup.unlink()
                self._fsync_dir()
            finally:
                stage.unlink(missing_ok=True)

    def recover_full_legacy_cache(self):
        """Offline startup recovery when the full disk cannot checkpoint its WAL.

        Copy database and WAL locally, remove only disposable candle blobs from the
        copy, then preserve a compact, validated backup on the actual volume before
        replacing anything. If the backup cannot fit, leave every original byte.
        """
        if self.cache_path==self.path: return 0
        backup=self.path.with_name(self.path.name+'.archive-recovery.gz')
        if backup.exists():
            self._restore_compacted_backup(backup)
            return 0
        if not self.path.exists(): return 0
        stage=backup.with_name(backup.name+'.stage')
        with tempfile.TemporaryDirectory(prefix='scanner-recovery-') as tmp:
            candidate=Path(tmp)/'legacy.sqlite3'
            for suffix in ('','-wal'):
                src=Path(str(self.path)+suffix)
                if src.exists(): shutil.copyfile(src,Path(str(candidate)+suffix))
            with closing(sqlite3.connect(candidate)) as db:
                if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
                    raise RuntimeError('Legacy database copy integrity check failed')
                if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='snapshots'").fetchone(): return 0
                removed=db.execute('DELETE FROM snapshots').rowcount
                if not removed: return 0
                db.commit()
                db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
                db.execute('PRAGMA journal_mode=DELETE')
                db.execute('VACUUM')
                if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
                    raise RuntimeError('Compacted database integrity check failed')
            try:
                with stage.open('wb') as raw:
                    with gzip.GzipFile(fileobj=raw,mode='wb') as dst, candidate.open('rb') as src:
                        shutil.copyfileobj(src,dst)
                    raw.flush(); os.fsync(raw.fileno())
                # Check the durable compressed file byte for byte before committing it.
                with gzip.open(stage,'rb') as src, candidate.open('rb') as expected:
                    while True:
                        chunk=expected.read(1024*1024)
                        if src.read(len(chunk) or 1)!=chunk: raise RuntimeError('Archive backup verification failed')
                        if not chunk: break
                os.replace(stage,backup)
                self._fsync_dir()
            except OSError as exc:
                logging.warning('No space for durable compact archive; original kept: %s',exc)
                return 0
            finally:
                stage.unlink(missing_ok=True)
            self._restore_compacted_backup(backup)
            logging.info('Recovered full volume; removed %d disposable candle records',removed)
            return removed

    def reclaim_legacy_cache(self):
        """Only remove replaceable provider candles, never saved/archived report tables.

        Short transactions can reuse database pages even on a nearly full volume.
        Leave archive data in place, even if the host cannot compact the file.
        """
        if self.cache_path == self.path: return 0
        if self.path.with_name(self.path.name+'.archive-recovery.gz').exists():
            return self.recover_full_legacy_cache()
        if not self.path.exists(): return 0
        removed = 0
        try:
            with self.connect() as db:
                if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='snapshots'").fetchone(): return 0
                db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                db.execute("PRAGMA secure_delete=OFF")
                batch = 8
                while True:
                    try:
                        n = db.execute("DELETE FROM snapshots WHERE rowid IN (SELECT rowid FROM snapshots LIMIT ?)",(batch,)).rowcount
                    except sqlite3.OperationalError as exc:
                        db.rollback()
                        if not storage_error(exc) or batch == 1: raise
                        batch = 1
                        continue
                    db.commit()
                    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                    removed += n
                    if not n: break
                # VACUUM is transactional; if temporary space is insufficient SQLite
                # keeps the intact database with reusable pages. Never replace its file.
                try:
                    if not removed: return 0
                    db.execute("VACUUM")
                    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                except sqlite3.OperationalError as exc:
                    if not storage_error(exc): raise
                    logging.warning("Physical cache compaction deferred: %s",exc)
        except sqlite3.OperationalError as exc:
            if not storage_error(exc): raise
            logging.warning("Legacy cache cleanup stopped safely: %s",exc)
            try:
                removed += self.recover_full_legacy_cache()
            except (OSError,sqlite3.Error,RuntimeError) as recovery_error:
                logging.warning("Durable archive recovery deferred: %s",recovery_error)
        logging.info("Removed %d replaceable market-cache records", removed)
        return removed

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path, timeout=30)) as db, db:
            yield db

    @lru_cache(maxsize=64)
    def calendar(self, venue, cutoff, completed_daily=False):
        try:
            return feeds.exchange_sessions(venue, cutoff, history_days=3000 if completed_daily else 1500, completed_daily=completed_daily)
        except (KeyError, ValueError):
            return feeds.exchange_sessions(venue, cutoff, completed_daily=completed_daily)

    def get_saved(self, key):
        with self.cache_connect() as db:
            row = db.execute("""SELECT cutoff,currency,source_url,fetched,full_refresh,payload
                FROM snapshots WHERE venue=? AND code=? AND provider=?""", key).fetchone()
        if row is None:
            return None
        try:
            return (*row[:-1], json.loads(zlib.decompress(row[-1])))
        except (ValueError, zlib.error):
            return None

    def save(self, key, cutoff, currency, url, now, full_refresh, records):
        payload = zlib.compress(json.dumps(records, separators=(',', ':'), allow_nan=False).encode())
        with self.cache_write_lock, self.cache_connect() as db:
            if self.cache_path != self.path:
                # Keep actual DB pages bounded, accounting for SQLite overhead;
                # evict oldest replaceable candles before the page limit is reached.
                page_size = db.execute("PRAGMA page_size").fetchone()[0]
                limit = CACHE_LIMIT_BYTES // page_size
                db.execute(f"PRAGMA max_page_count={limit}")
                used = db.execute("PRAGMA page_count").fetchone()[0] - db.execute("PRAGMA freelist_count").fetchone()[0]
                if used*page_size + len(payload) + 1024*1024 > CACHE_LIMIT_BYTES:
                    db.execute("DELETE FROM snapshots WHERE rowid IN (SELECT rowid FROM snapshots ORDER BY fetched LIMIT 32)")
            db.execute("""INSERT INTO snapshots VALUES (?,?,?,?,?,?,?,?,?)
                ON CONFLICT(venue,code,provider) DO UPDATE SET
                cutoff=excluded.cutoff,currency=excluded.currency,source_url=excluded.source_url,
                fetched=excluded.fetched,full_refresh=excluded.full_refresh,payload=excluded.payload
                WHERE excluded.cutoff>=snapshots.cutoff""",
                (*key,cutoff,currency,url,now,full_refresh,payload))

    def clean(self, records, cutoff, sessions, ends):
        bars = feeds.verified_bars([r[:5] for r in records], cutoff, sessions, ends)
        volumes = {}
        for r in records:
            if len(r) > 5:
                try:
                    v = float(r[5])
                    if v >= 0 and v < float('inf'):
                        volumes[r[0]] = v
                except (ValueError, TypeError):
                    pass
        return [[*bar, volumes.get(bar.day)] for bar in bars]

    def clean_snapshot(self, records, cutoff, sessions, ends):
        # An older gap must not invalidate an otherwise complete legacy window.
        # Never bridge or interpolate gaps: the wide-base scanner gets only verified history.
        try:
            return self.clean(records, cutoff, sessions, ends)
        except feeds.FeedError:
            start = (date.fromisoformat(cutoff)-timedelta(days=364)).isoformat()
            recent = [r for r in records if r[0] >= start]
            return self.clean(recent, cutoff, sessions, ends)

    def wait_for_recovery(self):
        # One bounded cooldown wait shared by the recovery pass, not per ticker.
        delays = [max(0, gate.blocked_until-gate.clock()) for gate in self.gates.values()]
        delay = max((d for d in delays if d <= 30), default=0)
        if delay:
            time.sleep(delay)

    def get(self, provider, venue, code, cutoff, *, volume=False, history_days=366, completed_daily=False, instrument='stock'):
        key = (venue, code, provider)
        gate = self.gates[provider]
        with self.locks[hash(key) % len(self.locks)]:
            _, ends, sessions = self.calendar(venue, cutoff, completed_daily)
            now = self.clock()
            try:
                old = self.get_saved(key) if self.cache_ready else None
            except sqlite3.OperationalError as exc:
                if not storage_error(exc): raise
                self.warn_cache(exc)
                old = None
            def result(currency, url, rows, access):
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
                    return gate.call(lambda: feeds.yahoo(venue, code, cutoff, volume=True, history_days=HISTORY))
                return gate.call(lambda: feeds.stock_analysis(venue, code, volume=True, instrument='ETF')) if instrument.casefold() == 'etf' else gate.call(lambda: feeds.stock_analysis(venue, code, volume=True))

            # Never mix sources, or reuse cached future observations in a historical scan.
            incremental = (provider == 'Yahoo Finance' and old and old[0] <= cutoff
                           and 0 <= now-old[4] < FULL_REFRESH_SECONDS
                           and (date.fromisoformat(cutoff)-date.fromisoformat(old[0])).days <= 30)
            access = 'full download'
            full_time = now
            if incremental:
                start = (date.fromisoformat(old[0])-timedelta(days=OVERLAP)).isoformat()
                _, currency, new, url = gate.call(lambda: feeds.yahoo(
                    venue, code, cutoff, volume=True, history_days=HISTORY, start_day=start))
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
            try:
                if not self.cache_ready: raise sqlite3.OperationalError("unable to open database file")
                self.save(key,cutoff,currency,url,now,full_time,rows)
            except sqlite3.OperationalError as exc:
                if not storage_error(exc): raise
                self.warn_cache(exc)
                access += " (cache write unavailable)"
            return result(currency,url,rows,access)


def coverage(rows, *, wide=False):
    """Account for every listing, never confuse a failed pattern with missing OHLC."""
    excluded = sum(r['status'] == 'excluded instrument' for r in rows)
    verified = sum(bool(r.get('last_candle')) and r.get('last_candle') == r.get('market_cutoff',r.get('completed_week')) for r in rows)
    unresolved = len(rows)-excluded-verified
    counts = {}
    access = {}
    for r in rows:
        mode = r.get('data_access')
        if mode:
            access[mode] = access.get(mode,0)+1
        if r['status'] != 'excluded instrument' and not (
                r.get('last_candle') and r.get('last_candle') == r.get('market_cutoff',r.get('completed_week'))):
            counts[r['status']] = counts.get(r['status'],0)+1
    return dict(total=len(rows), excluded=excluded, eligible=len(rows)-excluded,
                volume_unverified=sum(r['status']=='volume unverified' for r in rows),
                verified=verified, unverified=unresolved,
                coverage_pct=round(100*verified/max(1,len(rows)-excluded),2),
                incomplete=bool(unresolved), failures=counts, data_access=access,
                wide_evaluated=sum(r.get('wide_base',{}).get('status') in {
                    'matched','no qualifying wide base','bearish latest week',
                    'no rejection evidence','higher timeframe unconfirmed'}
                    and all(x.get('reason') != 'insufficient completed periods'
                            for x in r.get('wide_base',{}).get('context',{}).values())
                    for r in rows) if wide else None)


def default_store(*, separate_cache=False):
    path = os.environ.get('SCANNER_CACHE_PATH')
    mount = os.environ.get('RAILWAY_VOLUME_MOUNT_PATH')
    persistent = path or (str(Path(mount)/'ohlcv.sqlite3') if mount else '/tmp/stock-scanner/ohlcv.sqlite3')
    cache = '/tmp/stock-scanner/market-cache.sqlite3' if separate_cache and mount else None
    return MarketStore(persistent, cache_path=cache)
