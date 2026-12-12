"""Research-inspired supply/demand approximations, not complete proprietary trading methods."""
from statistics import median
from scanner import aggregate, week
from structure import geometry, relative_volume
from wide_base import ema
from demand_reversal import true_range

SPRING='spring and low supply test'
CONTRACTION='volatility contraction'


def evaluate_supply(daily,volume,context):
    weeks=aggregate(daily)
    if len(weeks)<26 or len(daily)<90:
        return dict(status='insufficient history',matches=[])
    last=weeks[-1]
    pos,wick,body=geometry(last)
    if body<=-.5 and pos<=.35:
        return dict(status='bearish latest week',matches=[])
    ratio=relative_volume(daily,volume,weeks)
    matches=[]
    def add(family,origin,trigger,stop,support,evidence,rejection,strength):
        close=daily[-1].close
        if not stop<close<=trigger:
            return
        risk=100*(1-stop/close)
        distance=100*(trigger/close-1)
        if risk>10 or distance>5:
            return
        alignment=sum(n for k,n in [('weekly',8),('monthly',6),('quarterly',6)] if context.get(k,{}).get('confirmed'))
        points=dict(structure=strength,higher_timeframes=alignment,retest=18,rejection=12,
            volume=10,entry_risk=round(max(0,10-distance-.35*risk),2))
        matches.append(dict(family=family,state='pending breakout',score=round(sum(points.values()),2),
            score_components=points,origin_week=origin,signal_week=last.day,latest_close=close,
            support=support,trigger=trigger,invalidation=stop,risk_pct=risk,
            distance_to_trigger_pct=distance,volume_ratio=ratio,rejection=rejection,evidence=evidence))

    # A spring must breach an established floor and reclaim it. Require a
    # subsequent higher-low test with demonstrably lower volume and spread.
    b=daily[-1]
    for i in range(len(daily)-3,max(30,len(daily)-16),-1):
        spring=daily[i]
        base=daily[i-30:i]
        floor=min(x.low for x in base)
        ceiling=max(x.high for x in base)
        atr=true_range(base)
        if not atr or not .06<=ceiling/floor-1<=.40:
            continue
        touches=[j for j,x in enumerate(base) if x.low<=floor+atr*.5]
        if not touches or max(touches)-min(touches)<5:
            continue
        sp,_,_=geometry(spring)
        if not floor-max(atr*.75,floor*.01)<=spring.low<floor<spring.close or sp<.55:
            continue
        middle=daily[i+1:-1]
        if min(x.low for x in middle)<=spring.low or min(x.close for x in middle)<floor*.99:
            continue
        if max(x.high for x in middle)<floor+atr:
            continue
        bp,bw,bb=geometry(b)
        if not spring.low<b.low<=floor+atr*.65 or not b.close>floor or bp<.60 or not (bw>=.20 or bb>=.30):
            continue
        if b.high-b.low>min(atr,spring.high-spring.low)*.8:
            continue
        base_vol=[volume.get(x.day) for x in base]
        sv,tv=volume.get(spring.day),volume.get(b.day)
        if None in base_vol or sv is None or tv is None or median(base_vol)<=0 or sv<=0 or tv<=0:
            continue
        if tv>min(sv*.8,median(base_vol)*.8):
            continue
        add(SPRING,spring.day,b.high,spring.low,floor,
            dict(spring=spring,test=b,base_floor=floor,base_ceiling=ceiling,
                 test_volume_ratio=tv/sv,test_vs_base_volume=tv/median(base_vol)),
            'higher low with reduced supply',25)
        break

    # VCP-inspired three chronological blocks: contracting range and higher
    # floors, declining session-normalised volume, rising trend and a near pivot.
    prior=weeks[:-1]
    trend=ema([x.close for x in prior],20)
    if trend[-1]>trend[-5] and last.close>trend[-1] and last.close>=.85*max(x.high for x in weeks[-26:]):
        blocks=[prior[-12:-8],prior[-8:-4],prior[-4:]]
        floors=[min(x.low for x in block) for block in blocks]
        tops=[max(x.high for x in block) for block in blocks]
        widths=[t/f-1 for t,f in zip(tops,floors)]
        block_vol=[]
        by_week={}
        for bar in daily:
            by_week.setdefault(week(bar.day),[]).append(volume.get(bar.day))
        for block in blocks:
            sessions=[v for bar in block for v in by_week[week(bar.day)]]
            block_vol.append(median(sessions) if sessions and None not in sessions else None)
        pivot=max(tops[-1],last.high)
        stop=min(floors[-1],last.low)
        if (widths[0]>=.08 and .0<widths[2]<=.12 and widths[1]<=widths[0]*.8 and widths[2]<=widths[1]*.8
                and floors[0]<floors[1]<=floors[2] and last.low>=floors[-1]*.98
                and last.close<=tops[-1] and pos>=.55 and (wick>=.20 or body>=.25)
                and None not in block_vol and 0<block_vol[2]<=block_vol[1]*.9 and block_vol[2]<=block_vol[0]*.8):
            add(CONTRACTION,blocks[0][0].day,pivot,stop,floors[-1],
                dict(range_pct=[100*x for x in widths],support_levels=floors,
                     median_session_volume=block_vol,weekly_rejection=last),
                'contracting supply with rising support',25)
    return dict(status='matched' if matches else 'no qualifying supply pattern',matches=matches)
