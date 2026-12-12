"""Owner chart inspired AMR heuristic; no historical performance claim."""
from statistics import median
from scanner import aggregate, week

FAMILY = 'macro accumulation manipulation reclaim'


def evaluate_amr(daily, volumes, context):
    bars = aggregate(daily)
    matches = []
    if len(bars) < 34:
        return dict(status='insufficient history', matches=[])
    # Evaluate only completed signal weeks; freeze the first rejection per structure.
    for j in range(max(33, len(bars)-8), len(bars)):
        candle = bars[j]
        span = candle.high-candle.low
        if span <= 0 or (min(candle.open,candle.close)-candle.low)/span < .35 or (candle.close-candle.low)/span < .60:
            continue
        for e in range(max(29,j-4),j):
            bull, prev = bars[e],bars[e-1]
            width = bull.high-bull.low
            if not width or bull.close<=bull.open or (bull.close-bull.open)/width<.55:
                continue
            if not (prev.close<prev.open and bull.open<=prev.close and bull.close>=prev.open) and not (bull.close>prev.high and bull.close-bull.open>=median(x.high-x.low for x in bars[e-8:e])):
                continue
            for m in range(max(26,e-40),e-4):
                for n in (26,39,52,78,104,156):
                    if m<n:
                        continue
                    base=bars[m-n:m]
                    atr=median(x.high-x.low for x in base)
                    if atr<=0:
                        continue
                    pivots=[(i,x.low) for i,x in enumerate(base[1:-1],1) if x.low<=min(base[i-1].low,base[i+1].low)]
                    if len(pivots)<3:
                        continue
                    for _,level in pivots:
                        tol=max(level*.025,atr*.5)
                        touches=[i for i,v in pivots if abs(v-level)<=tol]
                        distinct=[]
                        for i in touches:
                            if not distinct or i-distinct[-1]>=3:
                                distinct.append(i)
                        if len(distinct)<3 or distinct[-1]-distinct[0]<n*.45:
                            continue
                        support=median(base[i].low for i in distinct)
                        if min(x.close for x in base)<support-tol or max(x.high for x in base)<support+2*atr:
                            continue
                        if not bars[m].close<support-max(tol,support*.03) or bars[m-1].close<support-tol:
                            continue
                        lows=[i for i in range(m+1,e) if bars[i].low<=min(bars[i-1].low,bars[i+1].low)]
                        for a in lows:
                            for z in lows:
                                if not 3<=z-a<=20:
                                    continue
                                low1,low2=bars[a].low,bars[z].low
                                if min(low1,low2)>support*.95 or abs(low1-low2)>max(atr,low1*.12):
                                    continue
                                neckline=max(x.high for x in bars[a+1:z])
                                if neckline-min(low1,low2)<atr or bull.close<neckline:
                                    continue
                                if min(x.low for x in bars[z+1:j+1])<min(low1,low2):
                                    continue
                                if abs(candle.low-support)>max(atr*1.5,support*.08) and abs(candle.low-neckline)>atr:
                                    continue
                                if candle.close<neckline or candle.low>=candle.close:
                                    continue
                                trigger,stop=candle.high,candle.low
                                later=[x for x in daily if x.day>candle.day]
                                if any(x.low<=stop or x.high>trigger for x in later):
                                    continue
                                close=daily[-1].close
                                if not stop<close<=trigger or 1-stop/close>.12 or trigger/close-1>.06:
                                    continue
                                current=[volumes.get(x.day) for x in daily if week(x.day)==week(bull.day)]
                                prior=[volumes.get(x.day) for x in daily if bars[e-8].day<x.day<=bars[e-1].day]
                                ratio=median(current)/median(prior) if current and prior and None not in current+prior and median(prior)>0 else None
                                points=dict(accumulation=min(25,15+len(distinct)*2),manipulation=15,w_structure=20,displacement=15,rejection=15,volume=min(10,5*ratio) if ratio is not None else 0)
                                matches.append(dict(family=FAMILY,state='pending breakout',score=sum(points.values()),score_components=points,origin_week=base[0].day,signal_week=candle.day,latest_close=close,support=support,trigger=trigger,invalidation=stop,volume_ratio=ratio,rejection='post displacement lower wick',evidence=dict(base_weeks=n,support_touches=[base[i].day for i in distinct],breakdown=bars[m].day,w_lows=[bars[a].day,bars[z].day],neckline=neckline,displacement=bull.day,rejection_week=candle.day,manipulation_low=min(low1,low2))))
        if matches:
            break
    return dict(status='matched' if matches else 'no qualifying AMR',matches=sorted(matches,key=lambda x:x['score'],reverse=True)[:1])
