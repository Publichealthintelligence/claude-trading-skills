"""Reuse archived shared OHLCV cache and immutable PR2 stock universe."""
import sys
from pathlib import Path
from datetime import date
from functools import lru_cache
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.with_name('weekly-reversal')))
import feeds
from market_store import default_store
from research import discover
from thematic import expand
from etf_performance import returns, window_for
TEMPLATE=HERE.with_name('weekly-reversal-pr2')/'stock_groups_template.csv'
@lru_cache(maxsize=1)
def universe():
    return expand(feeds.universe(feeds.csv_values(TEMPLATE.read_text(encoding='utf-8-sig'))))
@lru_cache(maxsize=1)
def store():
    return default_store(separate_cache=True)
@lru_cache(maxsize=128)
def calendar(venue, cutoff):
    return feeds.exchange_sessions(venue,cutoff,history_days=3000,completed_daily=True)
@lru_cache(maxsize=100000)
def following(venue,day):
    return feeds.next_exchange_session(venue,day)
def evaluate(row,as_of,spy=None):
    result=dict(row,setups=[])
    if row['instrument'].casefold() == 'etf':
        return evaluate_etf(row,as_of)
    if row['instrument'].casefold() not in {'stock','adr'}:
        return dict(result,status='excluded instrument')
    venue,code=row['venue'],row['code']
    if venue not in feeds.CALENDARS:
        return dict(result,status='unavailable',reason='Unsupported exchange')
    attempts=[]
    try: cutoff,ends,sessions=calendar(venue,as_of)
    except Exception as e: return dict(result,status='unavailable',reason='Exchange calendar unavailable')
    for provider in ('Yahoo Finance','Stock Analysis'):
        try:
            _,currency,bars,url,access=store().get(provider,venue,code,cutoff,volume=True,history_days=2922,completed_daily=True)
            if not bars or bars[-1][0]!=cutoff: raise ValueError('Stale history')
            if bars[-1][4]<feeds.FLOORS[currency]:
                return dict(result,status='excluded price floor',latest_close=bars[-1][4],currency=currency)
            expected=sessions[-min(253,len(bars)):]
            if [b[0] for b in bars[-len(expected):]]!=list(expected):
                raise ValueError('Missing recent daily sessions')
            setups=[discover(bars)]
            if setups[0]['status']=='unavailable': raise ValueError(setups[0]['reason'])
            return dict(result,status='evaluated',setups=setups,latest_close=bars[-1][4],daily_change_pct=100*(bars[-1][4]/bars[-2][4]-1),market_cutoff=cutoff,currency=currency,provider=provider,source_url=url,data_access=access,attempts=attempts,benchmark=relative_context(row,bars,spy or {}),**weekly_performance(bars,ends))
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

def weekly_performance(bars,ends):
    """Only compare closes of the two latest completed exchange weeks."""
    expected=sorted(ends or ())[-2:]
    closes={b[0]:b[4] for b in bars}
    if len(expected)==2 and all(d in closes and closes[d]>0 for d in expected):
        return dict(weekly_change_pct=100*(closes[expected[1]]/closes[expected[0]]-1),
                    weekly_session=expected[1])
    return dict(weekly_change_pct=None,weekly_session=None)

def evaluate_etf(row, as_of, *, refresh_window=None):
    """Manual refresh requests fresh short histories, never unfinished stock candles."""
    result = dict(row, setups=[])
    venue, code = row['venue'], row['code']
    attempts = []
    try:
        window = refresh_window or window_for(calendar(venue, as_of)[2])
        market = store()
    except Exception:
        return dict(result, status='unavailable', reason='ETF calendar or market store unavailable')
    for provider in ('Yahoo Finance', 'Stock Analysis'):
        try:
            if refresh_window is None:
                # Existing full scans use the shared, verified closed-session cache.
                _, currency, bars, url, access = market.get(
                    provider, venue, code, window.session, volume=True,
                    history_days=366, completed_daily=True, instrument='ETF')
            else:
                # Share the rate limiters, but never write intraday bars to the scan cache.
                gate = market.gates[provider]
                if provider == 'Yahoo Finance':
                    _, currency, bars, url = gate.call(
                        lambda: feeds.yahoo(venue, code, window.session, history_days=21))
                else:
                    _, currency, bars, url = gate.call(
                        lambda: feeds.stock_analysis(venue, code, instrument='ETF'))
                access = 'ETF refresh'
            if currency != 'USD':
                raise ValueError('Unexpected ETF currency')
            return dict(result, status='thematic evaluated', currency=currency,
                        provider=provider, source_url=url, data_access=access,
                        attempts=attempts, **returns(bars, window))
        except Exception as exc:
            attempts.append(dict(provider=provider, reason=type(exc).__name__ + ': ' + str(exc)[:160]))
    return dict(result, status='unavailable', reason='No verified ETF history', attempts=attempts)
