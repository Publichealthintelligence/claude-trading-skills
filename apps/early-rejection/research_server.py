"""Standalone early rejection scanner; no ChatGPT or LLM dependency."""
import csv, io, json, os, threading, logging, zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4
from research_data import universe, evaluate, evaluate_etf, store, benchmark, calendar
from etf_performance import us_window
from thematic import reports, active_rows, scan_order
from research import VERSION, ranked, STRONG, RANKING_VERSION, RANK_WEIGHTS, sector_focus
HERE=Path(__file__).resolve().parent
lock=threading.RLock(); cancel=threading.Event()
state={'running':False,'rows':[],'done':0,'total':0}
storage_maintenance={}
# Separate, temporary ETF results. A refresh never saves, deletes or replaces a stock scan.
etf_state = {}


def etf_snapshot():
    with lock:
        return dict(etf_state, rows=list(etf_state.get('rows', [])))


def refresh_funds(listings):
    try:
        window = us_window()
        # Initialise the shared gates once before dispatching the first batch.
        store()
        with lock:
            etf_state.update(session=window.session, daily_base=window.previous,
                             weekly_base=window.week_base, intraday=window.intraday)
        def quote(row):
            return evaluate_etf(row, window.session, refresh_window=window)
        with ThreadPoolExecutor(max_workers=4) as pool:
            for i in range(0, len(listings), 4):
                if cancel.is_set():
                    break
                batch = list(pool.map(quote, listings[i:i + 4]))
                with lock:
                    etf_state['rows'].extend(batch)
                    etf_state['done'] += len(batch)
                    etf_state['verified'] += sum(r['status'] == 'thematic evaluated' for r in batch)
    except Exception:
        logging.exception('ETF refresh failed')
        with lock:
            etf_state['error'] = 'ETF refresh failed. Please try again.'
    finally:
        with lock:
            etf_state.update(running=False, partial=etf_state['done'] < etf_state['total'],
                             completed_at=datetime.now(timezone.utc).isoformat())
            logging.info('ETF refresh session=%s verified=%s attempted=%s total=%s',
                         etf_state.get('session'), etf_state['verified'],
                         etf_state['done'], etf_state['total'])


def etf_response(data, refresh):
    """Return all listings even if a provider fails or the user stops early."""
    rows = refresh['rows'] if refresh.get('started_at') else data['rows']
    funds = [r for r in universe() if r['instrument'] == 'ETF']
    groups = reports(rows, funds)
    groups.pop('stocks')
    return dict(etf_refresh={k: v for k, v in refresh.items() if k != 'rows'},
                thematic=groups)


def saved(value=None):
    with store().connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS daily_research_v2_saved (id INTEGER PRIMARY KEY CHECK(id=1),payload TEXT NOT NULL)')
        if value is not None:
            db.execute('INSERT OR REPLACE INTO daily_research_v2_saved VALUES (1,?)',(zlib.compress(json.dumps(value,allow_nan=False).encode()),))
            return value
        row=db.execute('SELECT payload FROM daily_research_v2_saved WHERE id=1').fetchone()
        return json.loads(zlib.decompress(row[0]) if isinstance(row[0],bytes) else row[0]) if row else None
def delete_saved_scans():
    """Delete only known scan report tables, never provider candles or settings."""
    tables = ('daily_research_v2_saved', 'daily_discovery_v1_saved',
              'weekly_a1_v1_saved', 'wyckoff_trial_saved')
    with store().connect() as db:
        existing = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        removed = 0
        for table in tables:
            if table in existing:
                removed += db.execute('DELETE FROM "' + table + '"').rowcount
    return removed

def restore():
    value=saved()
    if value is not None:
        rows=active_rows(value.get('rows',[]))
        total=len(universe())
        state.clear()
        state.update(value,rows=rows,done=len(rows),total=total,running=False,restored=True,
                     partial=len(rows)<total,unavailable=sum(r.get('status')=='unavailable' for r in rows))
    return value is not None
def work(as_of,listings):
    try:
        spy=benchmark(as_of)
        listings=scan_order(listings)
        with ThreadPoolExecutor(max_workers=4) as pool:
            for i in range(0,len(listings),4):
                if cancel.is_set(): break
                for result in pool.map(lambda row:evaluate(row,as_of,spy),listings[i:i+4]):
                    with lock:
                        state['rows'].append(result); state['done']+=1
        with lock:
            state.update(running=False,partial=state['done']<state['total'],unavailable=sum(r['status']=='unavailable' for r in state['rows']),completed_at=datetime.now(timezone.utc).isoformat())
            try: saved(state)
            except Exception: logging.exception('Could not save scan'); state['save_error']='Save failed; download now.'
    except Exception:
        logging.exception('Early rejection scan failed')
        with lock: state.update(running=False,partial=True,error='Scan failed. Partial results are not a complete scan.')
def snapshot():
    with lock:
        return dict(state,rows=list(state['rows']))
def safe(v):
    return "'"+v if isinstance(v,str) and v.startswith(('=','+','-','@','\t','\r')) else v
def distinct_ranked(candidates):
    """Best listing per ticker, sorted on quality rather than entry readiness."""
    seen=set(); out=[]
    for row,setup in candidates:
        symbol=row['symbol'].upper()
        if symbol in seen: continue
        seen.add(symbol); out.append((row,dict(setup,rank_position=len(out)+1)))
    return out

def shortlist(rows):
    return distinct_ranked(ranked(rows))[:20]

def compact_csv(rows):
    buf=io.StringIO(); w=csv.writer(buf); w.writerow(['ticker','stock name','setup type'])
    for r,s in shortlist(rows):w.writerow([safe(r['symbol']),safe(r['company']),safe(s['setup'])])
    return buf.getvalue()
def all_ranked_csv(rows):
    """Export all distinct qualifying stocks, with the global opportunity rank."""
    buf=io.StringIO(); w=csv.writer(buf); w.writerow(['ticker','stock name','ranking number'])
    for r,s in distinct_ranked(ranked(rows)):
        w.writerow([safe(r['symbol']),safe(r['company']),s['rank_position']])
    return buf.getvalue()

def evidence_csv(rows):
    buf=io.StringIO(); w=csv.writer(buf)
    fields=['status','setup','confirmation_date','support','support_date','support_kind','support_dates','lower_wick_pct','upper_wick_pct','wick_body_ratio','close_position','volume_ratio','distance_pct','distance_from_low_pct','entry_trigger','confirmation_above','invalidation','nearest_resistance','quality_score','rank_score','rank_position','score_components','ranking_version','reason']
    w.writerow(['ticker','stock name','exchange','groups','provider','source URL','open','high','low','close','volume']+fields)
    candidates=ranked(rows)
    scores={(r.get('venue'),r.get('code')):s for r,s in candidates}
    positions={(r.get('venue'),r.get('code')):s['rank_position'] for r,s in distinct_ranked(candidates)}
    for r in rows:
        for s in r.get('setups',[]):
            if not s.get('setup'):continue
            key=(r.get('venue'),r.get('code'))
            scored=scores.get(key,{})
            s=dict(s,rank_score=scored.get('rank_score'),rank_position=positions.get(key),score_components=json.dumps(scored['score_components'],sort_keys=True) if 'score_components' in scored else None,ranking_version=scored.get('ranking_version'))
            w.writerow([safe(v) for v in [r['symbol'],r['company'],r.get('venue'),'; '.join(r.get('groups',[])),r.get('provider'),r.get('source_url')]+[s.get('signal_ohlcv',{}).get(k) for k in ('open','high','low','close','volume')]+[s.get(k) for k in fields]])
    return buf.getvalue()
def response_data(data, refresh=None):
    data=dict(data,rows=active_rows(data['rows']))
    candidates=ranked(data['rows'])
    unique=distinct_ranked(candidates)
    scores={(r.get('venue'),r.get('code')):s for r,s in candidates}
    positions={(r.get('venue'),r.get('code')):s['rank_position'] for r,s in unique}
    rows=[]
    for r in data['rows']:
        key=(r.get('venue'),r.get('code'))
        score=scores.get(key)
        rows.append(dict(r,setups=[dict(score,rank_position=positions.get(key)) if score is not None and s.get('status') in STRONG else s for s in r.get('setups',[])]))
    stock_verified=sum(r.get('status')=='evaluated' for r in rows)
    etf_verified=sum(r.get('status')=='thematic evaluated' for r in rows)
    unavailable=sum(r.get('status')=='unavailable' for r in rows)
    excluded=len(rows)-stock_verified-etf_verified-unavailable
    cache_failures=sum('cache write unavailable' in (r.get('data_access') or '') for r in rows)
    thematic = reports(data['rows'], universe())
    meta = {}
    if refresh and refresh.get('started_at'):
        current = etf_response(data, refresh)
        thematic.update(current['thematic'])
        meta = current['etf_refresh']
    return dict(data,rows=rows,verified_stocks=stock_verified,verified_etfs=etf_verified,
        unavailable=unavailable,excluded=excluded,cache_failures=cache_failures,storage_maintenance=storage_maintenance,
        thematic=thematic,etf_refresh=meta,sector_focus=sector_focus(data['rows']),strong_count=len(candidates),distinct_strong_count=len(unique),ranking_version=RANKING_VERSION,rank_weights=RANK_WEIGHTS,
        ranked=[dict(listing={k:v for k,v in r.items() if k!='setups'},setup=s) for r,s in unique[:20]])
class Handler(BaseHTTPRequestHandler):
    def send(self,data,code=200,mime='application/json',filename=None):
        raw=(json.dumps(data,allow_nan=False) if mime=='application/json' else data).encode()
        self.send_response(code); self.send_header('Content-Type',mime+'; charset=utf-8'); self.send_header('Content-Length',str(len(raw))); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Cache-Control','no-store'); 
        if filename: self.send_header('Content-Disposition',f'attachment; filename="{filename}"')
        self.end_headers(); self.wfile.write(raw)
    def allowed(self):
        return self.headers.get('Host') in {f'localhost:{self.server.server_port}',f'127.0.0.1:{self.server.server_port}',os.environ.get('RAILWAY_PUBLIC_DOMAIN')}
    def do_GET(self):
        path=urlsplit(self.path).path
        if path=='/health': return self.send({'status':'ok','scanner':VERSION,'discovery':VERSION,'ai_required':False})
        if path=='/build-verification':
            try: return self.send(json.loads((HERE/'build_receipt.json').read_text()))
            except (OSError,ValueError): return self.send({'error':'Build receipt unavailable'},503)
        if not self.allowed(): return self.send({'error':'Invalid host'},403)
        if path=='/': return self.send((HERE/'research_dashboard.html').read_text(),mime='text/html')
        with lock:
            data = snapshot()
            refresh = etf_snapshot()
        if path=='/etfs': return self.send(etf_response(data, refresh))
        if path=='/status': return self.send(response_data(data, refresh))
        if path=='/ranked.csv':
            partial=data.get('running') or data.get('partial') or data.get('done',0)<data.get('total',0)
            filename='all-qualifying-stocks-partial.csv' if partial else 'all-qualifying-stocks.csv'
            return self.send(all_ranked_csv(data['rows']),mime='text/csv',filename=filename)
        if path=='/results.csv': return self.send(compact_csv(data['rows']),mime='text/csv')
        if path=='/discovery.csv': return self.send(evidence_csv(data['rows']),mime='text/csv')
        if path=='/evidence.csv': return self.send(evidence_csv(data['rows']),mime='text/csv')
        if path=='/results.json': return self.send(response_data(data))
        return self.send({'error':'Unknown endpoint'},404)
    def do_POST(self):
        if not self.allowed(): return self.send({'error':'Invalid host'},403)
        host=self.headers.get('Host'); origin=self.headers.get('Origin')
        scheme='https' if host==os.environ.get('RAILWAY_PUBLIC_DOMAIN') else 'http'
        if origin and origin!=f'{scheme}://{host}': return self.send({'error':'Invalid origin'},403)
        path=urlsplit(self.path).path
        try:
            length=int(self.headers.get('Content-Length','0'))
            if self.headers.get_content_type()!='application/json' or not 0<length<4096: raise ValueError('Invalid request')
            body=json.loads(self.rfile.read(length))
            if not isinstance(body,dict): raise ValueError('Expected JSON object')
            if set(body)-({'as_of'} if path=='/scan' else set()): raise ValueError('Unknown fields')
        except (ValueError,TypeError): return self.send({'error':'Invalid request'},400)
        with lock:
            if path in ('/stop', '/stop-etfs'):
                running = etf_state.get('running') if path == '/stop-etfs' else state['running']
                if running:
                    cancel.set()
                return self.send({'stopping': bool(running)}, 202)
            if etf_state.get('running'):
                return self.send({'error':'ETF refresh already running'},409)
            if state['running']: return self.send({'error':'Scan already running'},409)
            if path == '/refresh-etfs':
                funds = [r for r in universe() if r['instrument'] == 'ETF']
                etf_state.clear()
                etf_state.update(running=True, partial=True, done=0, total=len(funds),
                                 verified=0, rows=[], started_at=datetime.now(timezone.utc).isoformat())
                cancel.clear()
                threading.Thread(target=refresh_funds, args=(funds,), daemon=True).start()
                return self.send({'running': True, 'total': len(funds)}, 202)
            if path=='/delete-saved':
                try:
                    removed=delete_saved_scans()
                except Exception:
                    logging.exception('Saved scan deletion failed')
                    return self.send({'error':'Saved scan deletion failed'},500)
                etf_state.clear()
                state.clear(); state.update(running=False,rows=[],done=0,total=0)
                return self.send({'deleted':removed})
            if path=='/clear':
                etf_state.clear()
                state.clear(); state.update(running=False,rows=[],done=0,total=0); return self.send({'cleared':True})
            if path=='/restore':
                try:
                    restored = restore()
                    if restored: etf_state.clear()
                    return self.send({'restored':restored})
                except Exception: return self.send({'error':'Saved results unavailable'},500)
            if path!='/scan': return self.send({'error':'Unknown action'},404)
            try:
                as_of=date.fromisoformat(body.get('as_of') or datetime.now(timezone.utc).date().isoformat()).isoformat()
                if as_of>datetime.now(timezone.utc).date().isoformat(): raise ValueError('Future date')
                listings=universe()
            except (ValueError,TypeError): return self.send({'error':'Invalid scan settings'},400)
            etf_state.clear()
            calendar.cache_clear()  # A scan earlier today may have run before the close.
            state.clear(); state.update(running=True,rows=[],done=0,total=len(listings),scan_id=uuid4().hex,engine=VERSION,as_of=as_of,frames=['daily'],partial=True); cancel.clear()
            threading.Thread(target=work,args=(as_of,listings),daemon=True).start()
            return self.send({'running':True},202)
if __name__=='__main__':
    logging.basicConfig(level=logging.INFO)
    try:
        db=store()
        logging.info('Volume files before cleanup (bytes): %s',db.report_volume_inventory())
        before=db.path.stat().st_size if db.path.exists() else 0
        removed=db.reclaim_legacy_cache()
        after=db.path.stat().st_size if db.path.exists() else 0
        storage_maintenance.update(cache_separate=db.cache_path!=db.path,legacy_cache_records_removed=removed,report_database_bytes_before=before,report_database_bytes_after=after)
        logging.info('Storage maintenance: %s',storage_maintenance)
        logging.info('Volume files after cleanup (bytes): %s',db.report_volume_inventory())
    except Exception: logging.exception('Cache cleanup unavailable; archived reports preserved')
    try: restore()
    except Exception: logging.exception('Early rejection restore unavailable')
    with ThreadingHTTPServer(('0.0.0.0',int(os.environ.get('PORT','8080'))),Handler) as server: server.serve_forever()
