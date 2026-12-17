"""Reuse archived shared OHLCV cache and immutable PR2 stock universe."""
import sys,os
from pathlib import Path
from datetime import date
from functools import lru_cache
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.with_name('weekly-reversal')))
import feeds
from research_cache import DailyMarketStore, RETRIEVAL_DAYS
from research import discover
TEMPLATE=HERE.with_name('weekly-reversal-pr2')/'stock_groups_template.csv'
def universe():
    return feeds.universe(feeds.csv_values(TEMPLATE.read_text(encoding='utf-8-sig')))
def cache_path():
    path=os.environ.get('SCANNER_CACHE_PATH')
    mount=os.environ.get('RAILWAY_VOLUME_MOUNT_PATH')
    return Path(path or (str(Path(mount)/'ohlcv.sqlite3') if mount else '/tmp/stock-scanner/ohlcv.sqlite3'))
@lru_cache(maxsize=1)
def store():
    return DailyMarketStore(cache_path())
@lru_cache(maxsize=128)
def calendar(venue, cutoff):
    return feeds.exchange_sessions(venue,cutoff,history_days=3000,completed_daily=True)
@lru_cache(maxsize=100000)
def following(venue,day):
    return feeds.next_exchange_session(venue,day)
def evaluate(row,as_of,spy=None):
    result=dict(row,setups=[])
    if row['instrument'].casefold() not in {'stock','adr'}:
        return dict(result,status='excluded instrument')
    venue,code=row['venue'],row['code']
    if venue not in feeds.CALENDARS:
        return dict(result,status='unavailable',reason='Unsupported exchange')
    attempts=[]
    try: cutoff,_,sessions=calendar(venue,as_of)
    except Exception as e: return dict(result,status='unavailable',reason='Exchange calendar unavailable')
    for provider in ('Yahoo Finance','Stock Analysis'):
        try:
            _,currency,bars,url,access=store().get(provider,venue,code,cutoff,volume=True,history_days=RETRIEVAL_DAYS,completed_daily=True)
            if not bars or bars[-1][0]!=cutoff: raise ValueError('Stale history')
            if bars[-1][4]<feeds.FLOORS[currency]:
                return dict(result,status='excluded price floor',latest_close=bars[-1][4],currency=currency)
            expected=sessions[-min(253,len(bars)):]
            if [b[0] for b in bars[-len(expected):]]!=list(expected):
                raise ValueError('Missing recent daily sessions')
            setups=[discover(bars)]
            if setups[0]['status']=='unavailable': raise ValueError(setups[0]['reason'])
            return dict(result,status='evaluated',setups=setups,latest_close=bars[-1][4],market_cutoff=cutoff,currency=currency,provider=provider,source_url=url,data_access=access,attempts=attempts,benchmark=relative_context(row,bars,spy or {}))
        except Exception as e:
            attempts.append({'provider':provider,'reason':type(e).__name__+': '+str(e)[:160]})
    return dict(result,status='unavailable',reason='No verified daily history',attempts=attempts)

@lru_cache(maxsize=8)
def benchmark(as_of):
    """Optional context; one shared SPY series per as-of date; no AI calls."""
    try:
        cutoff,_,_=calendar('NYSEARCA',as_of)
        _,_,bars,url,_=store().get('Yahoo Finance','NYSEARCA','SPY',cutoff,volume=True,history_days=100,completed_daily=True)
        return dict(status='available',source_url=url,closes={r[0]:r[4] for r in bars})
    except Exception:
        return dict(status='unavailable')
def relative_context(row,bars,spy):
    if row['venue'] not in {'NYSE','NASDAQ','NYSEAMERICAN','NYSEARCA','BATS'}:
        return dict(status='not comparable')
    common=[r for r in bars if r[0] in spy.get('closes',{})]
    if spy.get('status')!='available' or len(common)<21 or common[-1][0]!=bars[-1][0]:
        return dict(status='unavailable')
    a,b=common[-21],common[-1]; closes=spy['closes']
    return dict(status='available',sessions=20,excess_return_pct=100*((b[4]/a[4]-1)-(closes[b[0]]/closes[a[0]]-1)),source_url=spy['source_url'])
