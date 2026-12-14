"""PR 24 presentation and controls around the immutable PR 2 engine."""
import json
import logging
import os
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from functools import lru_cache
from http.server import ThreadingHTTPServer
from itertools import islice
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

HERE = Path(__file__).resolve().parent
SOURCE = HERE.with_name('weekly-reversal-pr2')
sys.path.insert(0, str(SOURCE))
import app as original
import feeds
import scanner

REVISION = '5ca816f3a92683a86e7b6a3ca9b7c15b5c433c51'
UNIVERSE_SOURCE = 'Original PR 2 Stock Groups snapshot (6 December 2026)'
SCHEMA = 'pr2-dashboard-v1'
REFERENCES = HERE.with_name('stock-scanner-suite') / 'references'

def stock_groups():
    return feeds.csv_values(original.TEMPLATE.read_text(encoding='utf-8-sig'))

def saved_path():
    return Path(os.environ.get('PR2_SCAN_PATH', str(Path.home()/'pr2-saved-scan.json')))

def save_snapshot(state):
    path = saved_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name+'.tmp')
    with tmp.open('w', encoding='utf-8') as f:
        json.dump(dict(state, schema=SCHEMA, running=False, stopping=False), f, allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp,path)

def load_snapshot():
    try:
        value=json.loads(saved_path().read_text(encoding='utf-8'))
        if value.get('schema') == SCHEMA and isinstance(value.get('report'),dict):
            return dict(value,running=False,stopping=False)
    except FileNotFoundError:
        pass
    except (OSError,ValueError,TypeError,AttributeError):
        logging.exception('Saved scan unavailable')
    return None

@lru_cache(maxsize=128)
def current_cutoff(venue, today):
    try:
        return feeds.exchange_sessions(venue,today)[0]
    except (KeyError,ValueError):
        return None

def candle_evidence(candle):
    if not candle:
        return None
    day,o,h,l,c=candle
    width=h-l
    return dict(timeframe='weekly',date=day,open=o,high=h,low=l,close=c,
        volume=None,volume_status='unavailable from original OHLC feed',
        lower_wick_pct=100*(min(o,c)-l)/width if width else None,
        closing_position_pct=100*(c-l)/width if width else None)

def listing_card(row):
    # Only PR 2 itself can set the matched status. No PR 24 gate or score.
    if not row.get('weekly'):
        return None
    status=row['status']
    matched=status=='matched'
    support=row.get('support')
    signal=candle_evidence(row['weekly'])
    setup=dict(strategy='PR 2',family=row.get('pattern') or 'Weekly support rejection',
        state=status,eligible=matched,actionable=matched,original_score=row.get('score'),
        rank=row.get('rank'),entry_trigger=row.get('trigger'),support=support[3] if support else None,
        invalidation=row.get('weekly_invalidation'),risk_pct=row.get('downside_pct'),
        distance_to_trigger_pct=row.get('upside_pct'),signal_week=signal['date'],
        signal_ohlcv=signal,market_date=row.get('last_candle'),rejection=row.get('kind'),
        lifecycle_reason={'matched':'Original PR 2: fixed daily trigger not yet crossed.',
            'at trigger':'Original PR 2: price is at the trigger, not shortlisted.',
            'already triggered':'Original PR 2: entry already crossed.',
            'invalidated':'Original PR 2: structural invalidation.',
            'awaiting daily':'Original PR 2: awaiting the first daily pattern.'}.get(status,status),
        evidence=dict(support_week=support[0] if support else None,
            support_method=row.get('support_method'),weekly_confirmed=row.get('weekly_confirmed'),
            pattern_formed=row.get('pattern_formed'),first_alert=row.get('first_alert'),
            first_crossing=row.get('first_crossing'),daily_invalidation=row.get('daily_invalidation'),
            trigger_identifiable=row.get('trigger_identifiable'),daily_candles=row.get('daily'),
            historical=row.get('historical')))
    return dict(symbol=row['symbol'],company=row.get('company'),venue=row.get('venue'),
        code=row.get('code'),currency=row.get('currency'),groups=row.get('groups',[]),
        latest_close=row.get('latest_close'),market_cutoff=row.get('last_candle'),
        completed_week=row.get('completed_week'),source_url=row.get('source_url'),setups=[setup])

def rank_rows(rows):
    matches=sorted((r for r in rows if r['status']=='matched'),
                   key=lambda r:(r['score'],r['symbol'],r['venue']))
    return [dict(r,rank=i) for i,r in enumerate(matches,1)]

def live_cards(rows):
    ranks={(r.get('venue'),r.get('code'),r['symbol']):r['rank'] for r in rank_rows(rows)}
    cards=[]
    for row in rows:
        key=(row.get('venue'),row.get('code'),row['symbol'])
        card=listing_card(dict(row,rank=ranks.get(key)))
        if card is not None:
            cards.append(card)
    return cards

def partial_report(rows, alerts, controls, as_of, total):
    matches=rank_rows(rows)
    counts=Counter(r['status'] for r in rows)
    return dict(rows=rows,as_of=as_of,input_listings=total,counts=dict(counts),
        shortlist=matches[:10],stock_groups=original.group_focus(rows,matches),
        chart_setups=scanner.summary(alerts),daily_only_comparison=scanner.summary(controls),
        completed_weeks=sorted({r['completed_week'] for r in rows if 'completed_week' in r}),
        price_floors=feeds.FLOORS,partial=True)

def report_view(report):
    rows=report['rows']
    excluded=sum(r['status']=='excluded instrument' for r in rows)
    verified=sum(bool(r.get('last_candle')) and r.get('last_candle')==r.get('completed_week') for r in rows)
    eligible=len(rows)-excluded
    remaining=max(0,report['input_listings']-len(rows))
    counts=Counter(r['status'] for r in rows)
    return dict({k:v for k,v in report.items() if k!='rows'},
        data_coverage=dict(verified=verified,eligible=eligible,unverified=eligible-verified,
            excluded=excluded,not_processed=remaining,coverage_pct=round(100*verified/max(1,eligible),2),
            incomplete=bool(eligible-verified or remaining)),
        family_counts=dict(Counter(r.get('pattern','Weekly support rejection') for r in rows if r['status']=='matched')),
        stage_counts=dict(counts))

class ScanStopped(Exception):
    pass

def run_original(values, as_of, cancel, publish, progress):
    """Instrument only the original executor boundary; never change its evaluator.
    A batch contains at most four listings, preserving original ordering.
    Cancellation drains the in-flight batch, without starting further batches.
    """
    rows,alerts,controls=[],[],[]
    total=len(feeds.universe(values))
    class ObservedExecutor(ThreadPoolExecutor):
        def map(self, fn, *iterables, timeout=None, chunksize=1):
            if len(iterables)!=1:
                raise RuntimeError('Unexpected original executor contract')
            items=iter(iterables[0])
            while not cancel.is_set():
                batch=list(islice(items,4))
                if not batch:
                    return
                for result in super().map(fn,batch,timeout=timeout,chunksize=chunksize):
                    row,h,c=result
                    rows.append(row)
                    alerts.extend(h)
                    controls.extend(c)
                    publish(row)
                    yield result
                if cancel.is_set():
                    break
            raise ScanStopped()
    previous=original.ThreadPoolExecutor
    original.ThreadPoolExecutor=ObservedExecutor
    try:
        report=original.run(values,as_of,progress=progress)
        if cancel.is_set():
            report['partial']=len(report['rows'])<total
        return report
    except ScanStopped:
        return partial_report(rows,alerts,controls,as_of,total)
    finally:
        original.ThreadPoolExecutor=previous

class HostedWatchlist(original.Dashboard):
    state={'running':False}
    lock=threading.Lock()
    cancel=threading.Event()
    saved_available=False

    def local_host(self):
        hosts={f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}'}
        public=os.environ.get('RAILWAY_PUBLIC_DOMAIN')
        if public:
            hosts.add(public)
        return self.headers.get('Host') in hosts

    def end_headers(self):
        self.send_header('X-Content-Type-Options','nosniff')
        super().end_headers()

    def send_json(self,value,status=200):
        return self.respond(json.dumps(value,allow_nan=False),status=status)

    @classmethod
    def restore(cls):
        saved=load_snapshot()
        cls.saved_available=bool(saved)
        if saved:
            cls.state.clear()
            cls.state.update(saved)
        return bool(saved)

    def do_GET(self):
        path=urlsplit(self.path).path
        if path=='/health':
            return self.send_json(dict(status='ok',original_revision=REVISION,
                scanner='Stock Setup Scanner',strategy='PR 2',interface='PR 24'))
        if not self.local_host():
            return self.send_json({'error':'Invalid host.'},403)
        if path=='/':
            return self.respond((HERE/'dashboard.html').read_text(encoding='utf-8'),'text/html')
        if path in {'/references/ASA-entry-1.svg','/references/ASA-entry-2.svg'}:
            return self.respond((REFERENCES/path.rsplit('/',1)[-1]).read_text(encoding='utf-8'),'image/svg+xml')
        with self.lock:
            state=dict(self.state)
            rows=list(state.get('rows',[]))
            report=state.get('report')
            available=self.saved_available
        if path=='/status':
            state.pop('rows',None)
            state['saved_available']=available
            state['universe_source']=UNIVERSE_SOURCE
            state['live_matches']=live_cards(rows)
            state['outcome_counts']=dict(Counter(r['status'] for r in rows))
            state['current_market_cutoffs']={r['venue']:current_cutoff(r['venue'],original.today())
                for r in state['live_matches'] if r.get('venue')}
            if report is not None:
                state['report']=report_view(report)
            return self.send_json(state)
        if path in {'/results.csv','/results.json','/report.csv','/report.json'} and report is not None:
            if path.endswith('.csv'):
                return self.respond(original.csv_report(report),'text/csv')
            return self.send_json(report)
        return self.send_json({'error':'No report available.'},404)

    def do_POST(self):
        if not self.local_host():
            return self.send_json({'error':'Invalid host.'},403)
        action=urlsplit(self.path).path
        if action not in {'/scan','/stop','/clear','/restore'}:
            return self.send_json({'error':'Unknown action.'},404)
        host,origin=self.headers.get('Host'),self.headers.get('Origin')
        scheme='https' if host==os.environ.get('RAILWAY_PUBLIC_DOMAIN') else 'http'
        if origin and origin!=f'{scheme}://{host}':
            return self.send_json({'error':'Origin does not match this dashboard.'},403)
        try:
            size=int(self.headers.get('Content-Length','0'))
            if self.headers.get_content_type()!='application/json' or not 0<size<=16384:
                raise ValueError('Invalid request.')
            data=json.loads(self.rfile.read(size))
            if not isinstance(data,dict) or set(data)-({'as_of'} if action=='/scan' else set()):
                raise ValueError('Invalid request fields.')
            cutoff=date.fromisoformat(data.get('as_of') or original.today()).isoformat()
            if cutoff>original.today():
                raise ValueError('The scan date cannot be in the future.')
        except (ValueError,TypeError,AttributeError) as exc:
            return self.send_json({'error':str(exc)},400)
        with self.lock:
            if action=='/stop':
                if self.state.get('running'):
                    self.cancel.set()
                    self.state['stopping']=True
                return self.send_json({'running':self.state.get('running',False)},202)
            if self.state.get('running'):
                return self.send_json({'error':'A scan is already running.'},409)
            if action=='/clear':
                self.state.clear()
                self.state['running']=False
                return self.send_json({'cleared':True})
            if action=='/restore':
                return self.send_json({'restored':True}) if self.restore() else self.send_json({'error':'No saved scan.'},404)
            self.cancel.clear()
            self.state.clear()
            self.state.update(running=True,done=0,total=len(feeds.universe(stock_groups())),
                rows=[],scan_id=uuid4().hex)
        threading.Thread(target=self.scan,args=(cutoff,),daemon=True).start()
        return self.send_json({'running':True},202)

    @classmethod
    def scan(cls,as_of):
        def publish(row):
            with cls.lock:
                cls.state['rows'].append(row)
        def progress(done,total):
            with cls.lock:
                cls.state.update(done=done,total=total)
        try:
            report=run_original(stock_groups(),as_of,cls.cancel,publish,progress)
            report['universe_source']=UNIVERSE_SOURCE
            with cls.lock:
                completed=dict(cls.state,running=False,stopping=False,report=report,
                    rows=report['rows'],done=len(report['rows']),
                    cancelled=bool(report.get('partial')),completed_at=datetime.now(timezone.utc).isoformat())
                try:
                    save_snapshot(completed)
                    cls.saved_available=True
                except (OSError,ValueError):
                    logging.exception('Could not persist scan')
                    completed['save_error']='Results could not be saved; download them before leaving.'
                cls.state.update(completed)
        except Exception:
            logging.exception('Original PR 2 scan failed')
            with cls.lock:
                cls.state.update(running=False,stopping=False,error='Scan failed. Partial observations may be visible; please retry.')

if __name__=='__main__':
    port=int(os.environ.get('PORT','8080'))
    HostedWatchlist.restore()
    print(f'Original PR 2 {REVISION}; PR 24 dashboard; {len(feeds.universe(stock_groups()))} listings; listening on {port}',flush=True)
    with ThreadingHTTPServer(('0.0.0.0',port),HostedWatchlist) as server:
        server.serve_forever()
