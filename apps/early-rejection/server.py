"""Standalone early rejection scanner; no ChatGPT or LLM dependency."""
import csv, io, json, os, threading, logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4
from data import universe, evaluate, store, Settings, benchmark
from a1 import VERSION
from daily_discovery import VERSION as DISCOVERY_VERSION
HERE=Path(__file__).resolve().parent
lock=threading.RLock(); cancel=threading.Event()
state={'running':False,'rows':[],'done':0,'total':0}
def saved(value=None):
    with store().connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS daily_discovery_v1_saved (id INTEGER PRIMARY KEY CHECK(id=1),payload TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS weekly_a1_v1_saved (id INTEGER PRIMARY KEY CHECK(id=1),payload TEXT NOT NULL)')
        if value is not None:
            db.execute('INSERT OR REPLACE INTO daily_discovery_v1_saved VALUES (1,?)',(json.dumps(value,allow_nan=False),))
            return value
        row=db.execute('SELECT payload FROM daily_discovery_v1_saved WHERE id=1').fetchone()
        if row is None: row=db.execute('SELECT payload FROM weekly_a1_v1_saved WHERE id=1').fetchone()
        return json.loads(row[0]) if row else None
def restore():
    value=saved()
    if value is not None: state.clear(); state.update(value,running=False,restored=True)
    return value is not None
def work(as_of,frames,settings,listings):
    try:
        spy=benchmark(as_of)
        with ThreadPoolExecutor(max_workers=4) as pool:
            for i in range(0,len(listings),4):
                if cancel.is_set(): break
                for result in pool.map(lambda row:evaluate(row,as_of,frames,settings,spy),listings[i:i+4]):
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
def candidate_rows(rows):
    for r in rows:
        for s in r.get('setups',[]):
            if s.get('status')=='research_candidate': yield r,s
def compact_csv(rows):
    buf=io.StringIO(); w=csv.writer(buf); w.writerow(['ticker','stock name','setup type'])
    def safe(v): return "'"+v if isinstance(v,str) and v.startswith(('=','+','-','@','\t','\r')) else v
    seen=set()
    for r,s in candidate_rows(rows):
        key=(r.get('venue'),r.get('code'),s['setup'],s['timeframe'])
        if key in seen: continue
        seen.add(key); w.writerow([safe(r['symbol']),safe(r['company']),safe(s['setup']+' ('+s['timeframe']+')')])
    return buf.getvalue()
def csv_report(rows):
    buf=io.StringIO(); w=csv.writer(buf)
    w.writerow(['ticker','stock name','setup type','exchange','timeframe','state','signal date','developing','entry','invalidation','price','support','support date','origin low','distance pct','relative volume','volume change pct','open','high','low','close','volume','data source','source URL','market cutoff','weekly structural low','weekly low date','weekly context','weekly retracement pct','follow-through volume ratio','follow-through date','external high','external high date','BOS close','BOS date','protected low','protected low date','impulse high','impulse high date','retest low date','retracement pct','current retracement pct','Fibonacci 61.8','Fibonacci 75','Fibonacci 80','Fibonacci 88','Fibonacci zone'])
    def cell(v):
        return "'"+v if isinstance(v,str) and v.startswith(('=','+','-','@','\t','\r')) else v
    for r,s in candidate_rows(rows):
        w.writerow([cell(v) for v in [r['symbol'],r['company'],s['setup'],r.get('venue'),s['timeframe'],s.get('candidate_lifecycle'),s['confirmation_date'],s['developing'],s['entry_trigger'],s['invalidation'],r.get('latest_close'),s['support'],s['support_date'],s['origin_low'],s['distance_pct'],s['volume_ratio'],s['volume_change_pct'],*[s['signal_ohlcv'][k] for k in ('open','high','low','close','volume')],r.get('provider'),r.get('source_url'),r.get('market_cutoff'),s.get('weekly_context',{}).get('structural_low'),s.get('weekly_context',{}).get('structural_low_date'),s.get('weekly_context',{}).get('status'),s.get('weekly_context',{}).get('retracement_pct'),(s.get('follow_through_volume') or {}).get('relative_volume'),(s.get('follow_through_volume') or {}).get('date'),*[s.get(k) for k in ('external_high','external_high_date','bos_close','bos_date','protected_low','protected_low_date','impulse_high','impulse_high_date','retest_low_date','retracement_pct','current_retracement_pct','fib618','fib75','fib80','fib88','fib_zone')]]])
    return buf.getvalue()
def discovery_csv(rows):
    buf=io.StringIO(); w=csv.writer(buf)
    fields=['status','setup','confirmation_date','support','support_date','distance_pct','lower_wick_pct','wick_body_ratio','volume_ratio','weekly_a1_status','entry_trigger','confirmation_above','invalidation','nearest_resistance','reason']
    w.writerow(['ticker','stock name','exchange','groups','data source','source URL']+fields)
    def safe(v): return "'"+v if isinstance(v,str) and v.startswith(('=','+','-','@','\t','\r')) else v
    for r in rows:
        for s in r.get('setups',[]):
            if s.get('status','').startswith('daily_'):
                w.writerow([safe(v) for v in [r['symbol'],r['company'],r.get('venue'),'; '.join(r.get('groups',[])),r.get('provider'),r.get('source_url')]+[s.get(k) for k in fields]])
    return buf.getvalue()
class Handler(BaseHTTPRequestHandler):
    def send(self,data,code=200,mime='application/json'):
        raw=(json.dumps(data,allow_nan=False) if mime=='application/json' else data).encode()
        self.send_response(code); self.send_header('Content-Type',mime+'; charset=utf-8'); self.send_header('Content-Length',str(len(raw))); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Cache-Control','no-store'); self.end_headers(); self.wfile.write(raw)
    def allowed(self):
        return self.headers.get('Host') in {f'localhost:{self.server.server_port}',f'127.0.0.1:{self.server.server_port}',os.environ.get('RAILWAY_PUBLIC_DOMAIN')}
    def do_GET(self):
        path=urlsplit(self.path).path
        if path=='/health': return self.send({'status':'ok','scanner':VERSION,'discovery':DISCOVERY_VERSION,'ai_required':False})
        if not self.allowed(): return self.send({'error':'Invalid host'},403)
        if path=='/': return self.send((HERE/'dashboard.html').read_text(),mime='text/html')
        data=snapshot()
        if path=='/status': return self.send(data)
        if path=='/results.csv': return self.send(compact_csv(data['rows']),mime='text/csv')
        if path=='/discovery.csv': return self.send(discovery_csv(data['rows']),mime='text/csv')
        if path=='/evidence.csv': return self.send(csv_report(data['rows']),mime='text/csv')
        if path=='/results.json': return self.send(data)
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
            if set(body)-({'frames','base_bars','as_of'} if path=='/scan' else set()): raise ValueError('Unknown fields')
        except (ValueError,TypeError): return self.send({'error':'Invalid request'},400)
        with lock:
            if path=='/stop': cancel.set(); return self.send({'stopping':state['running']},202)
            if state['running']: return self.send({'error':'Scan already running'},409)
            if path=='/clear':
                state.clear(); state.update(running=False,rows=[],done=0,total=0); return self.send({'cleared':True})
            if path=='/restore':
                try: return self.send({'restored':restore()})
                except Exception: return self.send({'error':'Saved results unavailable'},500)
            if path!='/scan': return self.send({'error':'Unknown action'},404)
            try:
                frames=body.get('frames',['weekly'])
                if not isinstance(frames,list) or not frames or len(frames)!=len(set(frames)) or set(frames) not in ({'weekly'},{'weekly','daily'}): raise ValueError('Select a valid timeframe')
                base=body.get('base_bars',30)
                if type(base) is not int or not 30<=base<=156: raise ValueError('History length must be 30 to 156 weeks')
                as_of=date.fromisoformat(body.get('as_of') or datetime.now(timezone.utc).date().isoformat()).isoformat()
                if as_of>datetime.now(timezone.utc).date().isoformat(): raise ValueError('Future date')
                listings=universe()
            except (ValueError,TypeError): return self.send({'error':'Invalid scan settings'},400)
            state.clear(); state.update(running=True,rows=[],done=0,total=len(listings),scan_id=uuid4().hex,engine=VERSION,as_of=as_of,frames=frames,base_bars=base,partial=True); cancel.clear()
            threading.Thread(target=work,args=(as_of,frames,Settings(base_bars=base),listings),daemon=True).start()
            return self.send({'running':True},202)
if __name__=='__main__':
    try: restore()
    except Exception: logging.exception('Early rejection restore unavailable')
    with ThreadingHTTPServer(('0.0.0.0',int(os.environ.get('PORT','8080'))),Handler) as server: server.serve_forever()
