"""Weekly A1: external closing BOS, impulse Fibonacci, fresh bullish rejection."""
from dataclasses import dataclass
from statistics import mean
from math import isfinite
from engine import valid, aggregate, plain
VERSION='weekly-a1-structure-v1'
@dataclass(frozen=True)
class Settings:
    base_bars:int=30
    pivot:int=3
    min_prior_decline:float=.08
    min_impulse:float=.12
    preferred_min:float=.618
    preferred_max:float=.75
    maximum:float=.88
    max_distance:float=.05
    close_position:float=.60
    wick_ratio:float=2.
    volume_window:int=20

def scan(groups,s=Settings()):
    def no(reason,status='no_setup'):return dict(status=status,timeframe='weekly',reason=reason)
    if len(groups)<max(30,s.base_bars):return no('Insufficient verified weekly history','unavailable')
    b=[g['bar'] for g in groups]; n=len(b)
    if any(not valid(x) for x in b) or any(a[0]>=z[0] for a,z in zip(b,b[1:])):return no('Invalid weekly OHLCV','unavailable')
    latest=b[-1][4]; p=s.pivot; out=[]
    # Use latest or immediately prior weekly rejection only; no future pivot confirmation of the live low.
    for t in range(n-1,n-3,-1):
        d,o,h,l,c,v=b[t]
        for a in range(max(p+1,t-40),t-4):
            low=b[a][3]
            if a+p>=t or low>min(x[3] for x in b[a-p:a+p+1]):continue
            piv=[j for j in range(max(p,a-35),a-p) if b[j][2]>=max(x[2] for x in b[j-p:j+p+1]) and b[j][2]>=max(x[2] for x in b[j:a]) and b[j][2]/low-1>=s.min_prior_decline]
            if not piv:continue
            j=piv[-1]; prior=b[j][2]
            breaks=[k for k in range(a+1,t-1) if not groups[k]['developing'] and b[k][4]>prior and not any(x[3]<low for x in b[a+1:k+1])]
            if not breaks:continue
            k=breaks[0]; q=max(range(k,t),key=lambda i:b[i][2]); high=b[q][2]
            if high/low-1<s.min_impulse or t-q>16 or h>high:continue
            if min(x[3] for x in b[a+1:])<=low:continue
            # The impulse low must stay protected through the latest observation.
            pull=min(x[3] for x in b[q+1:t+1]); ret=(high-pull)/(high-low); now=(high-latest)/(high-low)
            if not s.preferred_min<=ret<=s.maximum or not .55<=now<=s.maximum:continue
            if min(x[3] for x in b[max(q+1,t-1):t+1])>pull*1.001 or not 0<=latest/pull-1<=s.max_distance:continue
            if any(x[3]<pull or x[2]>high for x in b[t+1:]):continue
            # Reject earlier recovery after the retest, not the high before the low printed.
            low_week=min(range(q+1,t+1),key=lambda i:b[i][3])
            if any(x[2]>pull*(1+s.max_distance) for x in b[low_week+1:t]):continue
            body=c-o; loc=(c-l)/(h-l) if h>l else 0
            wick=(o-l)/body if body>0 else None
            green=body>0 and (loc>=s.close_position or wick>=s.wick_ratio) and b[t-1][4]<b[t-1][1]
            days=len(groups[t]['days']); partial=groups[t]['developing']
            def comp(g):
                return sum(x[5] for x in g['days'][:days]) if partial and len(g['days'])>=days else (None if partial else g['bar'][5])
            vals=[comp(g) for g in groups[max(0,t-s.volume_window):t]]
            vals=[x for x in vals if x is not None and x>0]; prev=comp(groups[t-1])
            rv=v/mean(vals) if len(vals)>=5 else None; change=100*(v/prev-1) if prev else None
            status='research_candidate' if green else 'awaiting_rejection'
            if t<n-1 and not green:continue
            lifecycle=('volume_confirmed' if rv is not None and rv>=1.5 and change is not None and change>0 else 'early_rejection') if green else 'awaiting_rejection'
            if green and rv is None:status='awaiting_volume';lifecycle='awaiting_volume'
            zone='preferred' if ret<=s.preferred_max else 'extended'
            out.append(dict(status=status,timeframe='weekly',setup='A1 weekly bullish BOS Fibonacci rejection',candidate_lifecycle=lifecycle,confirmation_date=d,developing=partial,observed_sessions=days,external_high=prior,external_high_date=b[j][0],bos_date=b[k][0],bos_close=b[k][4],protected_low=low,protected_low_date=b[a][0],impulse_high=high,impulse_high_date=b[q][0],retest_low=pull,retest_low_date=b[low_week][0],retracement_pct=100*ret,current_retracement_pct=100*now,fib_zone=zone,fib618=high-.618*(high-low),fib75=high-.75*(high-low),fib80=high-.80*(high-low),fib88=high-.88*(high-low),support=prior,support_date=b[j][0],origin_low=pull,entry_trigger=c,invalidation=low,entry_zone_high=high-.618*(high-low),distance_pct=100*(latest/pull-1),volume_ratio=rv,volume_change_pct=change,volume_observations=len(vals),wick_body_ratio=wick,close_position=loc,signal_ohlcv=dict(date=d,timeframe='weekly',open=o,high=h,low=l,close=c,volume=v),reason='Fresh green weekly rejection after external closing BOS' if green else 'In Fibonacci zone; weekly bullish rejection not yet present'))
    if not out:return no('No fresh qualifying weekly external BOS and deep retracement')
    # Rank confirmed rejection before watchlist, most recent signal and most recent external pivot.
    return max(out,key=lambda z:(z['status']=='research_candidate',z['status']=='awaiting_volume',z['confirmation_date'],z['external_high_date'],z['protected_low_date']))
