"""Daily support rejection research, independent of the weekly A1 qualification."""
from statistics import mean, median
from engine import valid

VERSION = 'daily-support-discovery-v1'

def discover(bars, weekly_status=None):
    """Only the latest completed daily candle; prior support cannot use that candle."""
    def no(reason, status='no_setup'):
        return dict(timeframe='daily', status=status, reason=reason)
    if len(bars) < 21 or any(not valid(b) for b in bars[-253:]) or any(a[0]>=b[0] for a,b in zip(bars,bars[1:])):
        return no('Insufficient or invalid completed daily history', 'unavailable')
    hist=bars[-253:-1]
    d,o,h,l,c,v=bars[-1]
    if h<=l:
        return no('Zero range')
    width=h-l
    body=abs(c-o)
    lower=min(o,c)-l
    upper=h-max(o,c)
    loc=(c-l)/width
    ratio=lower/body if body else None
    strong=lower/width>=.50 and lower>=2*body and upper/width<=.25 and loc>=.65
    moderate=lower/width>=.35 and loc>=.60 and upper/width<=.35
    p=hist[-1]
    engulf=p[4]<p[1] and c>o and o<=p[4] and c>=p[1] and loc>=.65
    outside=l<p[3] and h>p[2] and c>o and loc>=.70
    patterns=[]
    if strong: patterns.append('Dragonfly-style rejection' if body/width<=.10 else 'Strong lower wick / pin bar')
    elif moderate: patterns.append('Moderate lower wick rejection')
    if engulf: patterns.append('Bullish engulfing')
    if outside: patterns.append('Bullish outside bar')
    atr=mean(max(b[2]-b[3],abs(b[2]-a[4]),abs(b[3]-a[4])) for a,b in zip(hist[-15:-1],hist[-14:]))
    # Fixed historical pivots with two neighbours on either side, plus a prior departure.
    # Relative tolerance adapts to volatility but is capped to avoid arbitrary support.
    candidates=[]
    for j in range(2,len(hist)-2):
        floor=hist[j][3]
        if floor>min(x[3] for x in hist[j-2:j+3]) or not any(x[3]>floor for x in hist[j-2:j]) or not any(x[3]>floor for x in hist[j+1:j+3]):
            continue
        tol=min(.04,max(.015,.5*atr/floor))
        if not floor*(1-tol)<=l<=floor*(1+tol):
            continue
        departures=[k for k in range(j+2,len(hist)) if hist[k][4]>=floor+max(.03*floor,atr)]
        if not departures:
            continue
        # A close well below the level after the independent departure invalidates it.
        k=departures[-1]
        if any(x[4]<floor*(1-tol) for x in hist[k+1:]):
            continue
        if c<floor and patterns:
            continue
        touches=[x[0] for x in hist[j:] if abs(x[3]/floor-1)<=tol]
        candidates.append((abs(l/floor-1),-j,floor,tol,touches,hist[j][0],hist[k][0]))
    if not candidates:
        if patterns:
            return dict(no('Rejection shape found; no causal historical support verified','daily_unverified'),
                        setup=' / '.join(patterns),confirmation_date=d,lower_wick_pct=100*lower/width,
                        close_position=loc,wick_body_ratio=ratio)
        return no('No historical support retest')
    _,_,floor,tol,touches,support_date,departure_date=min(candidates)
    sweep=l<floor<c
    if sweep and loc>=.65 and (c>o or lower/width>=.35): patterns.append('Support sweep and reclaim')
    if not patterns:
        return dict(no('Historical support touched; no bullish reversal confirmation','daily_developing'),
                    setup='Developing support retest',confirmation_date=d,support=floor,support_date=support_date)
    # Extended candles stay visible as pullback watchlist, not entry candidates.
    distance=100*(c/floor-1)
    origin_distance=100*(c/l-1)
    extended=origin_distance>5 or distance>5 or c-l>1.5*atr
    status='daily_pullback' if extended else 'daily_candidate'
    if c<=floor:
        status='daily_developing'
    resistance=[b[2] for i,b in enumerate(hist[2:-2],2)
                if b[2]>=max(x[2] for x in hist[i-2:i+3]) and b[2]>h]
    nearest=min(resistance) if resistance else None
    rv=v/mean(x[5] for x in hist[-20:])
    risk=c-l
    return dict(status=status,timeframe='daily',setup=' / '.join(patterns),
                candidate_lifecycle='awaiting_pullback' if extended else 'daily_research_only',
                confirmation_date=d,developing=False,entry_trigger=c,entry_zone_high=h,
                invalidation=l,origin_low=l,support=floor,support_date=support_date,
                support_dates=touches,support_departure_date=departure_date,
                support_tolerance_pct=100*tol,distance_pct=distance,
                distance_from_low_pct=origin_distance,lower_wick_pct=100*lower/width,
                upper_wick_pct=100*upper/width,wick_body_ratio=ratio,close_position=loc,
                volume_ratio=rv,volume_change_pct=100*(v/p[5]-1),atr14=atr,
                confirmation_above=h,pullback_zone=[max(l,floor*(1-tol)),min(c,max(floor,l)+.5*atr)],
                nearest_resistance=nearest,risk_reward_at_close=(nearest-c)/risk if nearest and risk>0 else None,
                weekly_a1_status=weekly_status or 'unavailable',
                signal_ohlcv=dict(date=d,timeframe='daily',open=o,high=h,low=l,close=c,volume=v),
                reason='Daily research only; weekly A1 qualification remains independent. '+('Extended from rejection: await pullback.' if extended else 'Fresh historical support rejection.'))
