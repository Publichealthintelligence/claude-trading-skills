"""Experimental weekly market-structure recognition. Legacy detectors are untouched."""
from statistics import median
from collections import defaultdict
from scanner import aggregate, week
from wide_base import ema, completed_periods, bullish_context, evaluate_wide_base, segment_floor

FAMILIES = ('consolidation retest', 'imbalance retest', 'structure break retest',
            'moving average retest', 'wide accumulation')


def geometry(b):
    span = b.high-b.low
    if span <= 0:
        return 0, 0, 0
    return ((b.close-b.low)/span, (min(b.open,b.close)-b.low)/span,
            (b.close-b.open)/span)


def rejection(b, previous, lower, upper):
    """A touched zone must be recovered, not merely approached."""
    pos, wick, body = geometry(b)
    if b.low >= lower*.97 and b.low <= upper*1.02 and b.close >= upper:
        if pos >= .60 and wick >= .25:
            return 'lower wick rejection', b.low, 12
        if pos >= .65 and body >= .40:
            return 'bullish recovery', b.low, 14
        if (b.close > b.open and previous.close < previous.open
                and b.open <= previous.close and b.close >= previous.open and pos >= .55):
            return 'bullish engulfing', b.low, 15
        if b.low < previous.low < b.close and pos >= .60:
            return 'sweep and reclaim', b.low, 13
    ppos, pwick, _ = geometry(previous)
    if (lower*.97 <= previous.low <= upper*1.02 and previous.close >= lower
            and b.low >= previous.low and b.close > max(previous.high, upper)
            and b.close > b.open and pos >= .55 and (pwick >= .20 or ppos >= .45)):
        return 'two week recovery', min(previous.low,b.low), 13
    return None


def pivots(bars, high, radius=2):
    field = 'high' if high else 'low'
    out = []
    for i in range(radius,len(bars)-radius):
        value = getattr(bars[i],field)
        others = [getattr(b,field) for b in bars[i-radius:i]+bars[i+1:i+radius+1]]
        if (value >= max(others) and value > min(others)) if high else (value <= min(others) and value < max(others)):
            out.append((i,value))
    return out


def period_context(bars, n, lag):
    result = bullish_context(bars,n,lag)
    highs, lows = pivots(bars[-30:],True), pivots(bars[-30:],False)
    result['higher_highs'] = len(highs)>=2 and highs[-1][1]>highs[-2][1]
    result['higher_lows'] = len(lows)>=2 and lows[-1][1]>lows[-2][1]
    if len(lows)>=2:
        result['last_swing_low']=lows[-1][1]
    result['structure_bullish'] = result['higher_highs'] and result['higher_lows']
    return result


def relative_volume(daily, volume, weekly):
    values=defaultdict(list)
    for b in daily:
        values[week(b.day)].append(volume.get(b.day))
    averages=[]
    for b in weekly[-11:]:
        v=values[week(b.day)]
        averages.append(sum(v)/len(v) if v and None not in v else None)
    if len(averages)!=11 or None in averages or median(averages[:-1])<=0:
        return None
    return averages[-1]/median(averages[:-1])


def evaluate_structure(daily, volume, next_session):
    """All evidence uses completed candles available at the cutoff."""
    w=aggregate(daily)
    if len(w)<26:
        return dict(status='insufficient history', matches=[], reason='26 completed weeks required')
    b,p=w[-1],w[-2]
    prior=w[:-1]
    context=dict(weekly=period_context(w,13,4),
                 monthly=period_context(completed_periods(daily,1,next_session),6,2),
                 quarterly=period_context(completed_periods(daily,3,next_session),3,2))
    if not next_session:
        for name in ('monthly','quarterly'):
            context[name]['confirmed']=False
            context[name]['reason']='period completion unavailable'
    pos,wick,body=geometry(b)
    if body<=-.5 and pos<=.35:
        return dict(status='bearish latest week', matches=[], context=context)
    avg=ema([x.close for x in prior],13)
    highs,lows=pivots(prior,True),pivots(prior,False)
    if not ((avg[-1]>avg[-5] and b.close>=avg[-1]*.98) or
            (context['weekly']['structure_bullish'] and b.close>=avg[-1]*.95)):
        return dict(status='weekly bullish context unconfirmed',matches=[],context=context)
    if lows and b.close<lows[-1][1]:
        return dict(status='broken weekly swing support',matches=[],context=context)
    ratio=relative_volume(daily,volume,w)
    matches={}
    def add(family, state, support, origin, evidence, confirmation=None, strength=25):
        trigger=b.high if confirmation else None
        stop=confirmation[1] if confirmation else support
        distance=100*(trigger/b.close-1) if trigger else None
        risk=100*(1-stop/b.close) if stop else None
        if confirmation and (risk is None or risk<=0 or distance<0):
            return
        align=sum(weight for key,weight in [('weekly',8),('monthly',6),('quarterly',6)]
                  if context[key]['confirmed'])
        proximity=abs((stop if confirmation else b.close)/support-1) if support else 1
        retest_points=max(0,20-100*proximity) if confirmation else max(0,8-20*proximity)
        points=dict(structure=strength, higher_timeframes=align,
                    retest=round(retest_points,2),
                    rejection=confirmation[2] if confirmation else 0,
                    volume=round(min(10,5*ratio),2) if ratio is not None else 0,
                    entry_risk=round(max(0,10-min(10,distance+0.35*risk)),2) if confirmation else 0)
        item=dict(family=family,state=state,score=round(sum(points.values()),2),
                  score_components=points, signal_week=b.day, origin_week=origin,
                  support=support, trigger=trigger,invalidation=stop,
                  distance_to_trigger_pct=distance,risk_pct=risk,
                  rejection=confirmation[0] if confirmation else None,
                  volume_ratio=ratio, latest_close=b.close, evidence=evidence)
        if family not in matches or item['score']>matches[family]['score']:
            matches[family]=item

    def retest(family, i, lo, hi, evidence, protected=None):
        # A retest needs a real excursion above the zone, then a return. Never
        # use the current candle to create the original support or breakout.
        if i>=len(w)-3 or lo<=0 or hi<lo:
            return
        after=w[i+1:-2]
        if not after or max(x.high for x in after)<hi*1.03:
            return
        if any(x.close<lo*.97 for x in w[i+1:-1]):
            return
        if protected is not None and min(x.low for x in w[i+1:])<=protected:
            return
        confirm=rejection(b,p,lo,hi)
        if confirm:
            add(family,'bullish retest',lo,w[i].day,
                dict(evidence,zone_low=lo,zone_high=hi),confirm)

    for i in range(max(12,len(w)-39),len(w)-3):
        x=w[i]
        xp,_,xb=geometry(x)
        typical=median(z.high-z.low for z in w[i-6:i])
        if xp<.60 or xb<=0 or x.close-x.open<.45*typical:
            continue
        # Compressed multiweek range, then actual resistance breakout.
        for n in (4,8,12):
            base=w[i-n:i]
            top=max(z.high for z in base)
            bottom=min(z.low for z in base)
            if top/bottom<=1.25 and sum(z.high>=top*.96 for z in base)>=2 and x.close>top:
                retest('consolidation retest',i,top,top,
                       dict(base_weeks=n,base_low=bottom,breakout_close=x.close))
        # A three-candle imbalance is confirmed by the third candle, not the middle.
        if i+1<len(w)-3 and w[i+1].low>w[i-1].high:
            lo,hi=w[i-1].high,w[i+1].low
            if hi/lo>=1.005:
                retest('imbalance retest',i+1,lo,hi,dict(displacement_week=x.day))
        # Confirmed swing high before breakout; protect the preceding swing low.
        hs=[(j,v) for j,v in highs if j+2<i and j>=i-26]
        ls=[(j,v) for j,v in lows if j+2<i and j>=i-26]
        if hs and ls:
            j,level=hs[-1]
            low_j,protected=ls[-1]
            if x.close>level>=w[i-1].close and protected<level:
                retest('structure break retest',i,level,level,
                       dict(swing_high_week=w[j].day,protected_low=protected,
                            protected_low_week=w[low_j].day),protected)
                # Also accept an independently confirmed higher-low support above
                # the broken swing, rather than require an exact resistance revisit.
                for k,level2 in lows:
                    if i<k<len(w)-3 and level2>max(protected*1.03,level) and min(z.low for z in w[k+1:])>=protected:
                        retest('structure break retest',k,level2,level2,
                               dict(breakout_week=x.day,swing_high=level,protected_low=protected),protected)
    for n in (20,50,100):
        if len(prior)<n+4:
            continue
        av=ema([x.close for x in prior],n)
        level=av[-1]
        if av[-1]>av[-5] and max(x.high for x in prior[-8:])>=level*1.08 and p.close>=level*.97:
            confirm=rejection(b,p,level,level)
            if confirm:
                add('moving average retest','bullish retest',level,p.day,
                    dict(ema_period=n,ema_slope_pct=100*(level/av[-5]-1)),confirm,22)

    if all(x['confirmed'] for x in context.values()):
        rounded=evaluate_wide_base(daily,volume,next_session)
        if rounded['status']=='matched':
            support=rounded['support']
            confirm=rejection(b,p,support,support) if rounded['entry_state']=='bullish retest' else None
            if rounded['entry_state']!='bullish retest' or confirm:
                add('wide accumulation',rounded['entry_state'],support,rounded['base_start'],
                    dict(shape='rounded',base_weeks=rounded['base_weeks'],segment_supports=rounded['segment_supports']),confirm)
        for n in (52,78,104,156):
            if len(prior)<n:
                continue
            base=prior[-n:]
            floors=[segment_floor(base[i*n//6:(i+1)*n//6]) for i in range(6)]
            ceiling=median(sorted(x.high for x in base)[-max(2,n//6):])
            support=floors[-1]
            if max(floors)/min(floors)>1.12 or support<floors[0]*.98 or ceiling/support>1.40 or b.low<support*.97:
                continue
            confirm=rejection(b,p,support,support)
            state='bullish retest' if confirm else 'breakout confirmed' if p.close<=ceiling<b.close else 'structure watchlist'
            if b.close>support and (confirm or state=='breakout confirmed' or b.close<=ceiling*1.03):
                add('wide accumulation',state,support,base[0].day,
                    dict(shape='horizontal',base_weeks=n,segment_supports=floors,resistance=ceiling),confirm,23)
    ranked=sorted(matches.values(),key=lambda x:(x['trigger'] is not None,x['score']),reverse=True)
    return dict(status='matched' if ranked else 'no qualifying structure',matches=ranked,context=context,
                score_version='provisional-v1', volume_ratio=ratio, verified_weeks=len(w))
