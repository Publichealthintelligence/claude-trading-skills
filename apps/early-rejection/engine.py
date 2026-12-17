"""Causal first support rejection; deterministic OHLCV, no AI service."""
from dataclasses import dataclass
from datetime import date
from statistics import mean, median
from math import isfinite

@dataclass(frozen=True)
class Settings:
    base_bars: int = 12 # minimum historical context, not a mandatory range
    max_distance: float = .03
    touch_tolerance: float = .015
    max_sweep: float = .025
    max_excursion: float = .05
    high_volume: float = 1.5
    early_volume: float = 1.2
    close_position: float = .65
    wick_ratio: float = 2.
    volume_window: int = 50

VERSION = 'early-support-rejection-v1'

def period(day, frame):
    d=date.fromisoformat(day)
    if frame=='daily': return day
    if frame=='weekly': return tuple(d.isocalendar()[:2])
    if frame=='monthly': return (d.year,d.month)
    raise ValueError('Unsupported timeframe')

def valid(b):
    return len(b)==6 and all(isinstance(x,(int,float)) and isfinite(x) and x>0 for x in b[1:]) and b[3]<=min(b[1],b[4])<=max(b[1],b[4])<=b[2]

def aggregate(rows, frame, sessions, next_session):
    """Include only verified sessions. Current incomplete period is explicitly marked."""
    expected={}; groups={}
    for day in sessions: expected.setdefault(period(day,frame),[]).append(day)
    for row in rows: groups.setdefault(period(row[0],frame),[]).append(row)
    result=[]
    for key,group in groups.items():
        if [r[0] for r in group]!=expected.get(key) or not all(valid(r) for r in group): continue
        partial=period(next_session(group[-1][0]),frame)==key
        result.append(dict(bar=(group[-1][0],group[0][1],max(r[2] for r in group),min(r[3] for r in group),group[-1][4],sum(r[5] for r in group)),days=tuple(group),developing=partial))
    return result

def plain(rows):
    return [dict(bar=tuple(b),days=(tuple(b),),developing=False) for b in rows]

def volume_metrics(groups,i,s):
    n=len(groups[i]['days'])
    partial=groups[i]['developing']
    def comparable(g):
        days=g['days']
        if partial:
            if len(days)<n: return None
            days=days[:n]
        return sum(x[5] for x in days)
    values=[comparable(g) for g in groups[max(0,i-s.volume_window):i]]
    values=[v for v in values if v is not None and v>0]
    prev=comparable(groups[i-1]) if i else None
    volume=groups[i]['bar'][5]
    return (volume/mean(values) if len(values)>=5 else None,
            volume/prev-1 if prev and prev>0 else None,len(values))

def scan(groups, frame, daily, s=Settings()):
    """Only current or previous period. Prior pivots use exclusively known bars."""
    no=lambda why,status='no_setup':dict(status=status,timeframe=frame,reason=why)
    if frame not in ('daily','weekly','monthly'): raise ValueError('Unsupported timeframe')
    if len(groups)<max(8,s.base_bars) or not daily: return no('Insufficient history','unavailable')
    bars=[g['bar'] for g in groups]
    if any(not valid(b) for b in bars) or any(a[0]>=b[0] for a,b in zip(bars,bars[1:])): return no('Invalid OHLCV','unavailable')
    if bars[-1][0]!=daily[-1][0]: return no('Latest period data missing','unavailable')
    latest=daily[-1][4]
    lookback={'daily':252,'weekly':156,'monthly':60}[frame]
    failures=[]
    for i in range(len(bars)-1,max(5,len(bars)-3),-1):
        d,o,h,l,c,v=bars[i]
        if c<=o or h<=l: failures.append('Not green'); continue
        body=c-o; wick=o-l; loc=(c-l)/(h-l)
        if loc<s.close_position and not (wick/body>=s.wick_ratio and loc>=.45):
            failures.append('Weak rejection'); continue
        # Count immediately preceding bearish candles; a prior green is not a new first signal.
        red=0
        for p in reversed(bars[:i]):
            if p[4]>=p[1]: break
            red+=1
        if red<1: failures.append('Not first green after pullback'); continue
        # The originating low includes the current pullback, not merely the signal candle.
        leg_start=max(0,i-red)
        origin=min(x[3] for x in bars[leg_start:i+1])
        if not 0<origin<=latest or latest/origin-1>s.max_distance:
            failures.append('Extended from originating low'); continue
        # A fresh low must have been touched on the rejection or immediately before it.
        if min(x[3] for x in bars[max(leg_start,i-1):i+1])>origin*(1+1e-9):
            failures.append('Low is no longer fresh'); continue
        candidates=[]
        for j in range(max(2,i-lookback),min(leg_start,i-3)):
            p=bars[j]; floor=p[3]
            if floor>min(x[3] for x in bars[j-2:j+3]) or not any(x[3]>floor for x in bars[j-2:j]) or not any(x[3]>floor for x in bars[j+1:j+3]): continue
            if not floor*(1-s.max_sweep)<=origin<=floor*(1+s.touch_tolerance): continue
            if c<floor or latest<floor or latest/floor-1>s.max_distance: continue
            ranges=[x[2]-x[3] for x in bars[max(0,j-10):j+1]]
            departure=floor+max(.035*floor,1.5*median(ranges))
            departures=[k for k in range(j+2,leg_start) if bars[k][4]>=departure and bars[k][3]>floor*(1+s.touch_tolerance)]
            if not departures: continue
            # Last independent departure must precede the new touch; no intervening failed support.
            k=departures[-1]
            if any(x[4]<floor*(1-s.max_sweep) for x in bars[j+1:i]): continue
            touches=[t for t in range(k+1,i+1) if bars[t][3]<=floor*(1+s.touch_tolerance)]
            if not touches or touches[0]<leg_start: continue
            candidates.append((abs(origin-floor)/floor,-j,j,floor,touches[0]))
        if not candidates: failures.append('No established prior support and fresh retest'); continue
        _,_,j,floor,touch=min(candidates)
        # Freeze anchor. Check actual completed daily path from first touch, including same-day high.
        anchor_day=groups[touch]['days'][0][0]
        path=[x for x in daily if x[0]>=anchor_day]
        if not path or min(x[3] for x in path)<origin*(1-1e-9) or max(x[2] for x in path)>origin*(1+s.max_excursion):
            failures.append('Post-touch excursion or lower low'); continue
        if any(x[0]>d and x[3]<=origin for x in path): failures.append('Invalidated rejection'); continue
        ratio,change,n=volume_metrics(groups,i,s)
        if ratio is None: failures.append('Insufficient comparable volume'); continue
        confirmed=ratio>=s.high_volume and change is not None and change>0
        follow=None
        if not confirmed and i+1<len(groups):
            nxt=bars[i+1]; fr,fc,fn=volume_metrics(groups,i+1,s)
            if nxt[4]>nxt[1] and nxt[4]>c and fr is not None and fr>=s.high_volume and fc is not None and fc>0:
                confirmed=True
                follow=dict(date=nxt[0],relative_volume=fr,volume_change_pct=100*fc,developing=groups[i+1]['developing'],observations=fn)
        early=ratio>=s.early_volume or (change is not None and change>=.20)
        status='research_candidate' if confirmed or early else 'awaiting_volume'
        lifecycle='volume_confirmed' if confirmed else 'early_rejection' if early else 'awaiting_volume'
        resistance=[x[2] for x in bars[max(2,i-lookback):leg_start] if x[2]>c and x[2]>=c*(1.01)]
        target=min(resistance) if resistance else None
        return dict(status=status,setup='First green support rejection',timeframe=frame,
                    candidate_lifecycle=lifecycle,confirmation_date=d,formation_date=d,
                    developing=groups[i]['developing'],observed_sessions=len(groups[i]['days']),
                    support=floor,support_date=bars[j][0],origin_low=origin,origin_date=min(bars[leg_start:i+1],key=lambda x:x[3])[0],
                    entry_trigger=c,invalidation=origin,entry_zone_high=origin*(1+s.max_distance),
                    optional_trigger=h,distance_pct=100*(latest/origin-1),support_distance_pct=100*(latest/floor-1),
                    max_excursion_pct=100*(max(x[2] for x in path)/origin-1),
                    volume_ratio=ratio,volume_change_pct=None if change is None else 100*change,volume_observations=n,follow_through_volume=follow,
                    wick_body_ratio=wick/body,close_position=loc,red_count=red,
                    resistance_reference=target,reward_risk=None if not target or latest<=origin or target<=latest else (target-latest)/(latest-origin),
                    signal_ohlcv=dict(date=d,timeframe=frame,open=o,high=h,low=l,close=c,volume=v),
                    reason='Fresh rejection; volume confirmed' if confirmed else 'Fresh rejection; stronger demand confirmation pending')
    return no('; '.join(dict.fromkeys(failures)) or 'No fresh rejection')

def structural_context(weeks, latest):
    """Causal 13-week impulse context. Distinguish minor daily retests from a fresh structural low."""
    if len(weeks)<8 or latest<=0:
        return dict(status='unavailable')
    bars=[g['bar'] for g in weeks[-13:]]
    j=min(range(len(bars)),key=lambda k:bars[k][3])
    low=bars[j][3]
    later=bars[j+1:]
    if not later:
        return dict(status='not_extended',structural_low=low,structural_low_date=bars[j][0])
    peak=max(b[2] for b in later)
    advance=peak/low-1
    retracement=(peak-latest)/(peak-low) if peak>low else None
    distance=latest/low-1
    extended=advance>=.12 and distance>.08 and retracement is not None and retracement<.50
    return dict(status='extended' if extended else 'not_extended',structural_low=low,
                structural_low_date=bars[j][0],subsequent_peak=peak,advance_pct=100*advance,
                distance_pct=100*distance,retracement_pct=None if retracement is None else 100*retracement)

def contextualize(signal,context):
    result=dict(signal,weekly_context=context)
    if signal.get('timeframe') in ('daily','weekly') and signal.get('status') in ('research_candidate','awaiting_volume'):
        if context.get('status')=='extended':
            result.update(status='extended_context',reason='Minor retest within an already extended weekly recovery')
        elif context.get('status')=='unavailable':
            result.update(status='context_unavailable',reason='Insufficient weekly history to verify structural extension')
    return result
