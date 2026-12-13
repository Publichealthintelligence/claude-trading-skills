"""HEI-inspired accumulation, sweep and selling-pressure absorption.
A deterministic, causal weekly OHLCV heuristic; not order-flow measurement.
"""
from statistics import median
from math import isfinite
from scanner import aggregate, week
from wide_base import completed_periods, period_key

ASSET_ID = 'HEI-W-20261212-001'
EARLY = 'accumulation sweep bullish reclaim'
LATE = 'post-recovery selling pressure absorption'


def _evaluate_asa(daily, volumes, context, bars, timeframe, audit=False):
    if len(bars) < (12 if timeframe=='quarterly' else 16):
        return dict(status='insufficient history', matches=[])
    latest = daily[-1]
    def key(day):
        return day if timeframe=='daily' else week(day) if timeframe=='weekly' else period_key(day,1 if timeframe=='monthly' else 3)
    period_volume={}
    for bar in daily:
        period_volume.setdefault(key(bar.day),[]).append(volumes.get(bar.day))
    def average(b):
        v=period_volume.get(key(b.day),[])
        return sum(v)/len(v) if v and all(isinstance(x,(int,float)) and isfinite(x) and x>=0 for x in v) else None
    def ratio(i):
        current=average(bars[i])
        prior=[average(x) for x in bars[max(0,i-10):i]]
        return current/median(prior) if current is not None and len(prior)==10 and None not in prior and median(prior)>0 else None
    def bullish_reclaim(red, green):
        width = green.high-green.low
        return (red.close<red.open and green.close>green.open and
                green.close>red.open and width>0 and
                (green.close-green.low)/width>=.55)
    def candle_data(b):
        return dict(date=b.day,open=b.open,high=b.high,low=b.low,close=b.close)
    matches = {}
    def emit(family, i, floor, stop, origin, evidence):
        signal = bars[i]
        later = [x for x in daily if x.day>signal.day]
        if not audit and (latest.close<=stop or any(x.low<=stop for x in later)):
            return
        risk=100*(1-stop/latest.close)
        distance=100*(signal.high/latest.close-1)
        crossed=any(x.high>signal.high for x in later)
        # Owner's entry is confirmation close, not a future break of its high.
        # The high remains a separate continuation reference in evidence.
        near_entry=abs(latest.close/signal.close-1)<=.04
        fresh=i>=len(bars)-2 and near_entry and 0<risk<=12
        state,trigger=('confirmed reclaim',None) if fresh else ('structure watchlist',None)
        rv=ratio(i)
        points=dict(structure=35, sweep_or_absorption=30, confirmation=25,
                    volume=min(10,5*rv) if rv is not None else 0)
        item=dict(family=family if timeframe=='weekly' else family+' ('+timeframe+')',state=state,score=round(sum(points.values()),2),
                  score_components=points,signal_week=signal.day,origin_week=origin,
                  support=floor,trigger=trigger,invalidation=stop,
                  latest_close=latest.close,volume_ratio=rv,
                  rejection='weekly bullish close above preceding bearish open',
                  evidence=dict(evidence, timeframe=timeframe,reference_asset=ASSET_ID,
                                confirmation=candle_data(signal),entry_confirmation_close=signal.close,
                                optional_continuation_high=signal.high,confirmation_level=signal.high,
                                trigger_crossed=crossed,risk_pct=risk,distance_pct=distance))
        rank=lambda x:(x['trigger'] is not None,x['signal_week'],x['score'])
        identity=(family,signal.day) if audit else family
        if identity not in matches or rank(item)>rank(matches[identity]):
            matches[identity]=item
    # Historical origins are identified before evaluating the later reaction.
    # Base contains only weeks BEFORE the stop hunt. No future pivot is used.
    origins=[]
    for j in range(max(9,len(bars)-32),len(bars)-1):
        sweep=bars[j]
        green=bars[j+1]
        if not bullish_reclaim(sweep,green) or green.open>sweep.close:
            continue
        for n in (4,6,8,12):
            if j<n+4:
                continue
            base=bars[j-n:j]
            atr=median(x.high-x.low for x in bars[j-n-4:j])
            if atr<=0:
                continue
            floor=min(x.low for x in base)
            ceiling=max(x.high for x in base)
            tolerance=max(.025*floor,.45*atr)
            touches=[k for k,x in enumerate(base) if x.low<=floor+tolerance]
            if len(touches)<2 or touches[-1]-touches[0]<2:
                continue
            if ceiling/floor-1>.25 or ceiling-floor<.6*atr:
                continue
            if not floor-max(.06*floor,1.25*atr)<=sweep.low<floor:
                continue
            if green.close<=floor or green.low<sweep.low:
                continue
            stop=min(sweep.low,green.low)
            origin=dict(base_start=base[0].day,base_end=base[-1].day,
                        base_floor=floor,base_ceiling=ceiling,
                        support_touches=[base[k].day for k in touches],
                        sweep=candle_data(sweep),initial_reclaim=candle_data(green),
                        sweep_volume_ratio=ratio(j),initial_volume_ratio=ratio(j+1))
            origins.append((j+1,floor,stop,origin))
            if j+1>=len(bars)-4:
                emit(EARLY,j+1,floor,stop,base[0].day,origin)
            break
    # Stage 2 requires the prior causal stage 1, advance to resistance,
    # then a significant bearish candle immediately reclaimed by a green one.
    for start,floor,origin_stop,origin in origins:
        for i in range(max(start+4,len(bars)-4),len(bars)):
            red,green=bars[i-1],bars[i]
            if not bullish_reclaim(red,green):
                continue
            run=bars[start+1:i-1]
            if len(run)<2 or any(x.low<=origin_stop for x in run):
                continue
            peak=max(run,key=lambda x:x.high)
            atr=median(x.high-x.low for x in bars[max(0,i-11):i-1])
            if atr<=0 or peak.high/bars[start].close-1<.06:
                continue
            # A prior peak is observable resistance, not a proven breaker block.
            if peak.high-red.low<max(.03*peak.high,atr):
                continue
            red_width=red.high-red.low
            if red_width<=0 or red.open-red.close<.7*atr or (red.open-red.close)/red_width<.45:
                continue
            if green.low<=origin_stop:
                continue
            # Require visible lower rejection wick on the confirming green candle.
            green_width=green.high-green.low
            rejection_wick=(min(green.open,green.close)-green.low)/green_width
            if rejection_wick<.20:
                continue
            # Red open must be near the recovery peak OR the red close must
            # return to a rising EMA support proxy. No future candle is used.
            earlier=bars[:i-1]
            ema=earlier[0].close
            previous_ema=ema
            for b in earlier[1:]:
                previous_ema=ema
                ema+=(2/21)*(b.close-ema)
            near_peak=red.open>=peak.high-max(1.5*atr,.04*peak.high)
            near_ema=ema>=previous_ema and abs(red.close-ema)<=max(atr,.04*ema)
            if not (near_peak or near_ema):
                continue
            stop=min(red.low,green.low)
            emit(LATE,i,floor,stop,bars[start].day,dict(origin,
                resistance=peak.high,resistance_date=peak.day,
                sell_effort=candle_data(red),sell_effort_body_atr=(red.open-red.close)/atr,
                sell_effort_volume_ratio=ratio(i-1),ema20_before_effort=ema,
                confirmation_lower_wick_pct=100*rejection_wick,
                close_above_bearish_open=green.close-red.open))
    return dict(status='matched' if matches else 'no qualifying ASA',
                matches=list(matches.values()),origins_found=len(origins))


def evaluate_asa(daily, volumes, context=None, next_session=None, weekly_cutoff=None):
    weekly=aggregate([b for b in daily if not weekly_cutoff or b.day<=weekly_cutoff])
    periods=[('weekly',weekly)]
    if weekly_cutoff is not None:
        periods.append(('daily',daily))
        if next_session:
            periods.extend([('monthly',completed_periods(daily,1,next_session)),('quarterly',completed_periods(daily,3,next_session))])
    matches=[]
    statuses={}
    for timeframe,bars in periods:
        result=_evaluate_asa(daily,volumes,context,bars,timeframe,audit=weekly_cutoff is not None)
        statuses[timeframe]=result['status']
        matches.extend(result['matches'])
    return dict(status='matched' if matches else 'no qualifying ASA',matches=matches,timeframe_status=statuses)
