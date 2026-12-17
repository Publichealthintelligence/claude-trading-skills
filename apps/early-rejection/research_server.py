"""Standalone early rejection scanner; no ChatGPT or LLM dependency."""
import csv, io, json, os, threading, logging, zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4
from research_data import universe, evaluate, store, benchmark, cache_path
from research import VERSION, ranked, STRONG
from research_cache import cache_status, clear_market_cache
HERE=Path(__file__).resolve().parent
lock=threading.RLock(); cancel=threading.Event()
state={'running':False,'rows':[],'done':0,'total':0}
def saved(value=None):
    with store().connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS daily_research_v2_saved (id INTEGER PRIMARY KEY CHECK(id=1),payload TEXT NOT NULL)')
        if value is not None:
            db.execute('INSERT OR REPLACE INTO daily_research_v2_saved VALUES (1,?)',(zlib.compress(json.dumps(value,allow_nan=False,separators=(',',':')).encode()),))
            return value
        row=db.execute('SELECT payload FROM daily_research_v2_saved WHERE id=1').fetchone()
        return json.loads(zlib.decompress(row[0]) if isinstance(row[0],bytes) else row[0]) if row else None
def restore():
    value=saved()
    if value is not None: state.clear(); state.update(value,running=False,restored=True)
    return value is not None
def work(as_of,listings):
    try:
        spy=benchmark(as_of)
        with ThreadPoolExecutor(max_workers=4) as pool:
            for i in range(0,len(listings),4):
                if cancel.is_set(): break
                for result in pool.map(lambda row:evaluate(row,as_of,spy),listings[i:i+4]):
                    with lock:
                        state['rows'].append(result); state['done']+=1
        with lock:
            state.update(running=False,partial=state['done']<state['total'],unavailable=sum(r['status']=='unavailable' for r in state['rows']),completed_at=datetime.now(timezone.utc).isoformat())
            try:
                state.pop('save_error',None);saved(state)
            except Exception: logging.exception('Could not save scan'); state['save_error']='Save failed; download now.'
    except Exception:
        logging.exception('Early rejection scan failed')
        with lock: state.update(running=False,partial=True,error='Scan failed. Partial results are not a complete scan.')
def snapshot():
    with lock:
        return dict(state,rows=list(state['rows']))
def safe(v):
    return "'"+v if isinstance(v,str) and v.startswith(('=','+','-','@','\t','\r')) else v
def compact_csv(rows):
    buf=io.StringIO(); w=csv.writer(buf); w.writerow(['ticker','stock name','setup type'])
    for r,s in ranked(rows):w.writerow([safe(r['symbol']),safe(r['company']),safe(s['setup'])])
    return buf.getvalue()
def evidence_csv(rows):
    buf=io.StringIO(); w=csv.writer(buf)
    fields=['status','setup','confirmation_date','support','support_date','support_kind','support_dates','lower_wick_pct','upper_wick_pct','wick_body_ratio','close_position','volume_ratio','distance_pct','distance_from_low_pct','entry_trigger','confirmation_above','invalidation','nearest_resistance','quality_score','rank_score','reason']
    w.writerow(['ticker','stock name','exchange','groups','provider','source URL','open','high','low','close','volume']+fields)
    scores={(r.get('venue'),r.get('code')):s['rank_score'] for r,s in ranked(rows)}
    for r in rows:
        for s in r.get('setups',[]):
            if not s.get('setup'):continue
            s=dict(s,rank_score=scores.get((r.get('venue'),r.get('code'))))
            w.writerow([safe(v) for v in [r['symbol'],r['company'],r.get('venue'),'; '.join(r.get('groups',[])),r.get('provider'),r.get('source_url')]+[s.get('signal_ohlcv',{}).get(k) for k in ('open','high','low','close','volume')]+[s.get(k) for k in fields]])
    return buf.getvalue()
def response_data(data):
    return dict(data,ranked=[dict(listing={k:v for k,v in r.items() if k!='setups'},setup=s) for r,s in ranked(data['rows'])])
class Handler(BaseHTTPRequestHandler):
    def send(self,data,code=200,mime='application/json'):
        raw=(json.dumps(data,allow_nan=False) if mime=='application/json' else data).encode()
        self.send_response(code); self.send_header('Content-Type',mime+'; charset=utf-8'); self.send_header('Content-Length',str(len(raw))); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Cache-Control','no-store'); self.end_headers(); self.wfile.write(raw)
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
        if path=='/cache-status':
            with lock:
                try:return self.send(cache_status(cache_path()))
                except Exception:
                    logging.exception('Cache status unavailable');return self.send({'error':'Cache status unavailable'},503)
        data=snapshot()
        if path=='/status': return self.send(response_data(data))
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
            if set(body)-({'as_of'} if path=='/scan' else {'confirm'} if path=='/clear-cache' else set()): raise ValueError('Unknown fields')
            if path=='/clear-cache' and (body.get('confirm') is not True or origin!=f'{scheme}://{host}'):raise ValueError('Explicit same-origin cache confirmation required')
        except (ValueError,TypeError): return self.send({'error':'Invalid request'},400)
        with lock:
            if path=='/stop': cancel.set(); return self.send({'stopping':state['running']},202)
            if state['running']: return self.send({'error':'Scan already running'},409)
            if path=='/clear-cache':
                try:
                    result=clear_market_cache(cache_path())
                    store.cache_clear()
                    benchmark.cache_clear()
                    if state.get('save_error') and state.get('rows'):
                        value=dict(state);value.pop('save_error',None)
                        try:saved(value);state.pop('save_error',None)
                        except Exception:logging.exception('Could not preserve current scan after clearing cache')
                    result['current_results_saved']=not bool(state.get('save_error'))
                    return self.send(result)
                except Exception:
                    logging.exception('Cache clear incomplete');return self.send({'error':'Cache clear could not complete safely. Saved results were not targeted; retry after checking storage.'},503)
            if path=='/clear':
                state.clear(); state.update(running=False,rows=[],done=0,total=0); return self.send({'cleared':True})
            if path=='/restore':
                try: return self.send({'restored':restore()})
                except Exception: return self.send({'error':'Saved results unavailable'},500)
            if path!='/scan': return self.send({'error':'Unknown action'},404)
            try:
                as_of=date.fromisoformat(body.get('as_of') or datetime.now(timezone.utc).date().isoformat()).isoformat()
                if as_of>datetime.now(timezone.utc).date().isoformat(): raise ValueError('Future date')
                listings=universe()
            except (ValueError,TypeError): return self.send({'error':'Invalid scan settings'},400)
            state.clear(); state.update(running=True,rows=[],done=0,total=len(listings),scan_id=uuid4().hex,engine=VERSION,as_of=as_of,frames=['daily'],partial=True); cancel.clear()
            threading.Thread(target=work,args=(as_of,listings),daemon=True).start()
            return self.send({'running':True},202)
if __name__=='__main__':
    try: restore()
    except Exception: logging.exception('Early rejection restore unavailable')
    with ThreadingHTTPServer(('0.0.0.0',int(os.environ.get('PORT','8080'))),Handler) as server: server.serve_forever()
