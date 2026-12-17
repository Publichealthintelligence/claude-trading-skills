"""Daily support rejection research. Independent of every archived weekly strategy."""
from math import isfinite
from statistics import mean

VERSION = 'daily-reversal-research-v2'
STRONG = frozenset(('strong_near_support','strong_await_pullback'))

def positive(x):
    return isinstance(x,(int,float)) and isfinite(x) and x>0

def valid(b):
    return len(b)==6 and all(positive(x) for x in b[1:5]) and b[3]<=min(b[1],b[4])<=max(b[1],b[4])<=b[2]

def discover(bars):
    """Only completed daily bars, with support evidence strictly before the signal."""
    def no(reason,status='no_setup',**fields):
        return dict(status=status,timeframe='daily',reason=reason,**fields)
    if len(bars)<21 or any(not valid(x) for x in bars[-253:]) or any(a[0]>=b[0] for a,b in zip(bars,bars[1:])):
        return no('Insufficient or invalid daily history','unavailable')
    hist=bars[-253:-1]; d,o,h,l,c,v=bars[-1]; p=hist[-1]
    if h<=l:return no('Zero candle range')
    width=h-l; body=abs(c-o); lower=min(o,c)-l; upper=h-max(o,c); loc=(c-l)/width
    wick=lower/width; uw=upper/width
    pin=wick>=.50 and lower>=2*body and uw<=.25 and loc>=.65
    engulf=p[4]<p[1] and c>o and o<=p[4] and c>=p[1] and loc>=.75 and body/width>=.50
    outside=l<p[3] and h>p[2] and c>o and loc>=.80 and body/width>=.50
    moderate=wick>=.35 and loc>=.60 and uw<=.35
    patterns=[]
    if pin:patterns.append('Strong lower wick / pin bar' if body/width>.10 else 'Dragonfly-style rejection')
    if engulf:patterns.append('Bullish engulfing')
    if outside:patterns.append('Bullish outside bar')
    if not patterns and moderate:patterns.append('Moderate lower wick')
    atr=mean(max(b[2]-b[3],abs(b[2]-a[4]),abs(b[3]-a[4])) for a,b in zip(hist[-15:-1],hist[-14:]))
    if atr<=0:return no('Zero historical volatility')
    candidates=[]
    for j,b in enumerate(hist):
        floor=b[3]; tol=min(.04,max(.015,.5*atr/floor))
        if not floor*(1-tol)<=l<=floor*(1+tol) or c<=floor:continue
        touches=[k for k,x in enumerate(hist[j:],j) if abs(x[3]/floor-1)<=tol]
        pivot=2<=j<len(hist)-2 and floor==min(x[3] for x in hist[j-2:j+3]) and any(x[3]>floor for x in hist[j-2:j]) and any(x[3]>floor for x in hist[j+1:j+3])
        departures=[k for k in range(j+1,len(hist)) if hist[k][4]>=floor+max(.05*floor,1.5*atr)]
        separated=bool(departures) and not any(x[4]<floor*(1-tol) for x in hist[departures[-1]+1:])
        recent=[k for k in touches if k>=len(hist)-8]
        recent_base=len(recent)>=2 and not any(x[4]<floor*(1-tol) for x in hist[recent[0]:])
        if not ((pivot and separated) or recent_base):continue
        kind='established pivot' if pivot and separated else 'recent repeated support'
        independent=0; last=-10
        for k in touches:
            if k-last>=3:independent+=1;last=k
        quality=(2 if kind=='established pivot' else 1,min(independent,3),min(len(recent),3),-abs(l/floor-1),j)
        candidates.append((quality,floor,tol,touches,kind,departures[-1] if separated else None))
    evidence=dict(confirmation_date=d,lower_wick_pct=100*wick,upper_wick_pct=100*uw,wick_body_ratio=lower/body if body else None,close_position=loc,signal_ohlcv=dict(date=d,timeframe='daily',open=o,high=h,low=l,close=c,volume=v if positive(v) else None),atr14=atr,daily_change_pct=100*(c/p[4]-1))
    if not candidates:
        return no('Reversal shape without verified preceding support','unverified_support',setup=' / '.join(patterns),**evidence) if patterns else no('No verified support retest')
    quality,floor,tol,touches,kind,departure=max(candidates,key=lambda x:x[0])
    sweep=l<floor<c
    if sweep and loc>=.70 and (c>o or moderate):patterns.append('Support sweep and reclaim')
    strong=pin or engulf or outside
    distance=100*(c/floor-1); origin_distance=100*(c/l-1)
    extended=distance>5 or origin_distance>5 or c-l>1.5*atr
    status=('strong_await_pullback' if extended else 'strong_near_support') if strong else ('moderate_rejection' if patterns else 'developing_support')
    vv=[x[5] for x in hist[-20:] if positive(x[5])]
    rv=v/mean(vv) if len(vv)==20 and positive(v) else None
    resistance=[b[2] for i,b in enumerate(hist[2:-2],2) if b[2]>=max(x[2] for x in hist[i-2:i+3]) and b[2]>h]
    nearest=min(resistance) if resistance else None
    score=round((40 if strong else 15 if patterns else 0)+20*wick+15*loc+8*quality[0]+3*quality[1]+(5 if sweep else 0)+min(5,max(0,(rv or 0)-1)*5)-min(12,max(0,origin_distance-5)),2)
    return no('Verified preceding support; '+('strong reversal, await pullback' if extended and strong else 'strong reversal near support' if strong else 'secondary watchlist'),status,
        setup=' / '.join(patterns) or 'Developing support retest',support=floor,support_date=hist[touches[0]][0],support_dates=[hist[k][0] for k in touches],support_kind=kind,independent_touches=quality[1],support_departure_date=hist[departure][0] if departure is not None else None,
        support_tolerance_pct=100*tol,distance_pct=distance,distance_from_low_pct=origin_distance,
        volume_ratio=rv,entry_trigger=c,confirmation_above=h,invalidation=l,origin_low=l,entry_zone_high=h,
        pullback_zone=[max(l,floor*(1-tol)),min(c,max(floor,l)+.5*atr)],nearest_resistance=nearest,
        risk_reward_at_close=(nearest-c)/(c-l) if nearest and c>l else None,quality_score=score,**evidence)

def ranked(rows):
    """Rank strong candidates, with descriptive same-session group participation."""
    groups={}
    for row in rows:
        if row.get('status')!='evaluated':continue
        s=next(iter(row.get('setups',[])),{})
        if s.get('status')=='unavailable':continue
        for g in set(row.get('groups',[])):
            key=(row.get('market_cutoff'),g)
            n=groups.setdefault(key,[0,0]);n[0]+=1;n[1]+=int(s.get('status') in STRONG)
    out=[]
    for row in rows:
        for s in row.get('setups',[]):
            if row.get('status')!='evaluated' or s.get('status') not in STRONG:continue
            peers=[(g,*groups[(row.get('market_cutoff'),g)]) for g in sorted(set(row.get('groups',[]))) if (row.get('market_cutoff'),g) in groups]
            boost=max((min(8,2*(k-1)) for _,n,k in peers),default=0)
            out.append((row,dict(s,rank_score=round(s['quality_score']+boost,2),group_context=[dict(group=g,evaluated=n,strong=k) for g,n,k in peers])))
    return sorted(out,key=lambda x:(-x[1]['rank_score'],x[0].get('venue',''),x[0].get('code','')))
