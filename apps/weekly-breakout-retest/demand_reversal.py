"""Weekly support rejection with independent daily demand confirmation."""
from statistics import median
from scanner import aggregate, week
from structure import geometry

FAMILY = 'weekly demand reversal'


def true_range(bars):
    return median(max(b.high-b.low, abs(b.high-a.close), abs(b.low-a.close))
                  for a,b in zip(bars,bars[1:])) if len(bars)>1 else 0


def levels(prior):
    floor=min(prior,key=lambda b:b.low)
    out=[(floor,floor.low,'prior range floor')]
    for i,b in enumerate(prior[1:-1],1):
        if b.low<=min(prior[i-1].low,prior[i+1].low):
            out.append((b,b.low,'confirmed swing low'))
        if b.high>=max(prior[i-1].high,prior[i+1].high) and any(x.close>b.high for x in prior[i+2:]):
            out.append((b,b.high,'former resistance'))
    return out


def first_demand(bars,start,low,support):
    for i in range(max(start,2),min(len(bars),start+13)):
        b,p=bars[i],bars[i-1]
        pos,wick,body=geometry(b)
        atr=true_range(bars[max(0,i-20):i])
        near=min(low*.06,max(low*.035,atr))
        recent=bars[max(start,i-3):i+1]
        if not atr or b.close<=support or b.low<low or pos<.55 or min(x.low for x in recent)>low+near:
            continue
        if b.low<p.low<b.close and pos>=.60 and b.close>=p.close:
            kind='liquidity sweep and reclaim'
        elif body>=.35 and pos>=.65 and b.close>p.close and b.high-b.low>=atr*.7:
            kind='bullish demand recovery'
        elif wick>=.35 and pos>=.60 and b.close>=p.close:
            kind='support wick rejection'
        elif i>start and b.close>max(x.high for x in bars[max(start,i-3):i]) and b.close>low+atr*.5 and body>0:
            kind='multi-session demand recovery'
        else:
            continue
        return i,kind,b.high,min(x.low for x in recent)
    return None


def evaluate_demand(daily,context=None,volume_ratio=None):
    """Evaluate every recent candidate; do not allow a failed later week to mask an earlier live setup."""
    w=aggregate(daily)
    diagnostics=[]
    if len(w)<13:
        return dict(status='insufficient history',matches=[],diagnostics=diagnostics)
    last=w[-1]
    last_pos,_,last_body=geometry(last)
    if last_body<=-.5 and last_pos<=.35:
        return dict(status='bearish latest week',matches=[],diagnostics=diagnostics)
    atr_now=true_range(daily[-21:])
    candidates=[]
    context=context or {}
    for j in range(len(w)-1,max(11,len(w)-5),-1):
        b=w[j]
        prior=w[max(0,j-26):j]
        pos,wick,body=geometry(b)
        d=dict(week=b.day)
        diagnostics.append(d)
        atr=true_range(prior[-11:])
        if b.high<=b.low or max(x.high for x in prior[-6:])<b.low*(1+min(.08,max(.035,atr/b.low))):
            d['stage']='insufficient preceding pullback';continue
        supports=[(c,level,method) for c,level,method in levels(prior)
                  if level*.96<=b.low<=level*1.04 and b.close>level]
        if not supports:
            d['stage']='no reclaimed support';continue
        base,support,method=min(supports,key=lambda x:abs(x[1]-b.low))
        confirmed=b.day
        if not (pos>=.55 and (wick>=.20 or body>=.25 or pos>=.75)):
            if j+1==len(w):
                d['stage']='weekly demand unconfirmed';continue
            nxt=w[j+1]
            if nxt.low<b.low or nxt.close<=max(b.open,b.close,support) or geometry(nxt)[0]<.55:
                d['stage']='weekly demand unconfirmed';continue
            confirmed=nxt.day
        start=min((i for i,x in enumerate(daily) if week(x.day)==week(b.day)),key=lambda i:daily[i].low)
        if any(x.low<b.low for x in daily[start+1:]) or last.close<=support:
            d['stage']='weekly support invalidated';continue
        pattern=first_demand(daily,start,b.low,support)
        if not pattern:
            d['stage']='awaiting daily demand';continue
        i,kind,trigger,stop=pattern
        later=daily[i+1:]
        if any(x.low<stop for x in later):
            d['stage']='daily support invalidated';continue
        risk=100*(1-stop/last.close)
        if not 0<risk<=12:
            d['stage']='excessive risk';continue
        crossings=[k for k in range(i+1,len(daily)) if daily[k].high>trigger]
        alert=max(confirmed,daily[i].day)
        distance=100*(trigger/last.close-1)
        if crossings or last.close>=trigger:
            crossing=crossings[0] if crossings else i
            if not (len(daily)-1-crossing<5 and last.close>=trigger and
                    last.close-trigger<=min(trigger*.04,atr_now) and last_pos>=.55):
                d['stage']='already moved';continue
            state='confirmed breakout nearby'
            # A crossed trigger is evidence, not an untriggered entry.
            entry_trigger=None
        elif 0<=distance<=min(6,100*max(atr_now*1.5,trigger*.01)/last.close):
            state='pending breakout'
            entry_trigger=trigger
        else:
            d['stage']='too far from trigger';continue
        align=sum(n for k,n in [('weekly',8),('monthly',6),('quarterly',6)] if context.get(k,{}).get('confirmed'))
        points=dict(structure=25,higher_timeframes=align,
                    retest=round(max(0,20-100*abs(b.low/support-1)),2),
                    rejection=round(min(15,7+8*max(pos,wick,body)),2),
                    volume=round(min(10,5*volume_ratio),2) if volume_ratio is not None else 0,
                    entry_risk=round(max(0,10-abs(distance)-.35*risk),2))
        d['stage']=state
        candidates.append(dict(family=FAMILY,state=state,score=round(sum(points.values()),2),
            score_components=points,signal_week=confirmed,origin_week=base.day,
            support=support,trigger=entry_trigger,confirmation_high=trigger,
            invalidation=stop,latest_close=last.close,volume_ratio=volume_ratio,
            rejection=kind,risk_pct=risk,distance_to_trigger_pct=distance,
            evidence=dict(weekly_rejection=b,weekly_invalidation=b.low,support_method=method,
                          daily_confirmation=daily[i],first_alert=alert,
                          first_crossing=daily[crossings[0]].day if crossings else None)))
    best=max(candidates,key=lambda x:(x['trigger'] is not None,x['score'],x['signal_week'])) if candidates else None
    return dict(status='matched' if best else 'no qualifying demand reversal',
                matches=[best] if best else [],diagnostics=diagnostics)
