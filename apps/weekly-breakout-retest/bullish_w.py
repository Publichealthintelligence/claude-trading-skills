"""Causal W breakout and rejection retest in an established uptrend."""
from statistics import median
from scanner import aggregate
from wide_base import completed_periods, ema

FAMILY='bullish W breakout rejection retest'

def evaluate_bwr(daily, volumes, context, next_session, weekly_cutoff=None):
    matches=[]
    periods=[('daily',daily),('weekly',aggregate([x for x in daily if not weekly_cutoff or x.day<=weekly_cutoff]))]
    if next_session:
        periods.extend([('monthly',completed_periods(daily,1,next_session)),('quarterly',completed_periods(daily,3,next_session))])
    for timeframe,bars in periods:
        if len(bars)<24:
            continue
        for j in range(max(23,len(bars)-5),len(bars)):
            ret=bars[j]
            width=ret.high-ret.low
            if width<=0 or (min(ret.open,ret.close)-ret.low)/width<.30 or (ret.close-ret.low)/width<.60:
                continue
            for b in range(max(22,j-8),j):
                breakout=bars[b]
                for a in range(max(16,b-24),b-4):
                    if bars[a].low>min(bars[a-1].low,bars[a+1].low):
                        continue
                    history=bars[:a]
                    trend=ema([x.close for x in history],20)
                    if trend[-1]<=trend[-5] or history[-1].close<trend[-1] or history[-1].close<=history[-12].close:
                        continue
                    atr=median(x.high-x.low for x in history[-12:])
                    if atr<=0:
                        continue
                    for z in range(a+3,b-1):
                        if bars[z].low>min(bars[z-1].low,bars[z+1].low):
                            continue
                        floor=min(bars[a].low,bars[z].low)
                        if abs(bars[a].low-bars[z].low)>max(atr,floor*.08):
                            continue
                        neck=max(x.high for x in bars[a+1:z])
                        if neck-floor<atr or breakout.close<=neck or any(x.close>neck for x in bars[z+1:b]):
                            continue
                        if min(x.low for x in bars[b+1:j+1])<=floor:
                            continue
                        if abs(ret.low-neck)>max(atr*.75,neck*.03) or ret.close<neck:
                            continue
                        trigger,stop=ret.high,ret.low
                        later=[x for x in daily if x.day>ret.day]
                        close=daily[-1].close
                        if weekly_cutoff is None and (any(x.low<=stop or x.high>trigger for x in later) or not stop<close<=trigger or 1-stop/close>.12 or trigger/close-1>.06):
                            continue
                        points=dict(trend=25,w_structure=25,breakout=20,retest=15,rejection=15)
                        matches.append(dict(family=FAMILY+' ('+timeframe+')',state='pending breakout',score=sum(points.values()),score_components=points,origin_week=bars[a].day,signal_week=ret.day,latest_close=close,support=neck,trigger=trigger,invalidation=stop,volume_ratio=None,rejection='neckline retest lower wick',evidence=dict(timeframe=timeframe,w_lows=[bars[a].day,bars[z].day],neckline=neck,breakout=breakout.day,rejection=ret.day)))
    best={}
    for item in matches:
        key=(item['family'],item['signal_week'],item['trigger'],item['invalidation']) if weekly_cutoff is not None else item['family']
        best.setdefault(key,item)
    return dict(status='matched' if best else 'no qualifying BWR',matches=list(best.values()))
