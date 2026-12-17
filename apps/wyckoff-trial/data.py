"""Reuse archived shared OHLCV cache and immutable PR2 stock universe."""
import sys
from pathlib import Path
from datetime import date
from functools import lru_cache
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.with_name('weekly-reversal')))
import feeds
from market_store import default_store
from engine import aggregate, scan, Settings
TEMPLATE=HERE.with_name('weekly-reversal-pr2')/'stock_groups_template.csv'
def universe():
    return feeds.universe(feeds.csv_values(TEMPLATE.read_text(encoding='utf-8-sig')))
@lru_cache(maxsize=1)
def store():
    return default_store()
@lru_cache(maxsize=128)
def calendar(venue, cutoff):
    return feeds.exchange_sessions(venue,cutoff,history_days=3000,completed_daily=True)
@lru_cache(maxsize=100000)
def following(venue,day):
    return feeds.next_exchange_session(venue,day)
def evaluate(row,as_of,frames=('daily','weekly','monthly'),settings=Settings()):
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
            _,currency,bars,url,access=store().get(provider,venue,code,cutoff,volume=True,history_days=2922,completed_daily=True)
            if not bars or bars[-1][0]!=cutoff: raise ValueError('Stale history')
            if bars[-1][4]<feeds.FLOORS[currency]:
                return dict(result,status='excluded price floor',latest_close=bars[-1][4],currency=currency)
            if any(x[5] is None or x[5]<=0 for x in bars): raise ValueError('Missing or zero volume in verified history')
            setups=[]
            next_days=dict(zip(sessions,sessions[1:]))
            def next_day(day):
                return next_days[day] if day in next_days else following(venue,day)
            for frame in frames:
                grouped=aggregate(bars,frame,sessions,next_day)
                setups.append(scan(grouped,frame,daily=bars, s=settings))
            return dict(result,status='evaluated',setups=setups,latest_close=bars[-1][4],market_cutoff=cutoff,currency=currency,provider=provider,source_url=url,data_access=access,attempts=attempts)
        except Exception as e:
            attempts.append({'provider':provider,'reason':type(e).__name__+': '+str(e)[:160]})
    return dict(result,status='unavailable',reason='No verified complete OHLCV',attempts=attempts)
