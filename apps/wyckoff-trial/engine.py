"""Bullish research detector. Sole trading source: uploaded Wyckoff Analytics PDF.
PDF pp. 6–9, 13–19. All numeric defaults are experimental engineering choices.
No candidate is certified as passing all nine buying tests.
"""
from dataclasses import dataclass
from datetime import date
from math import isfinite
from statistics import median

@dataclass(frozen=True)
class Settings:
    base_bars: int = 12
    touch_fraction: float = .12
    max_width: float = .35
    high_volume: float = 1.25
    low_volume: float = .8
    high_spread: float = 1.2
    low_spread: float = .8
    entry_risk_fraction: float = .25
    max_age: int = 5

def period(day, frame):
    d=date.fromisoformat(day)
    if frame=='daily': return day
    if frame=='weekly': return tuple(d.isocalendar()[:2])
    if frame=='monthly': return (d.year,d.month)
    raise ValueError('Unsupported timeframe')

def aggregate(rows, frame, sessions, next_session):
    """Only complete calendar periods, and all underlying observations required."""
    expected={}
    for day in sessions: expected.setdefault(period(day,frame),[]).append(day)
    groups={}
    for row in rows: groups.setdefault(period(row[0],frame),[]).append(row)
    result=[]
    for key,group in groups.items():
        if [r[0] for r in group]!=expected.get(key): continue
        if period(next_session(group[-1][0]),frame)==key: continue
        volume=sum(r[5] for r in group) if all(r[5] is not None and isfinite(r[5]) and r[5]>=0 for r in group) else None
        result.append((group[-1][0],group[0][1],max(r[2] for r in group),min(r[3] for r in group),group[-1][4],volume))
    return result

def count_targets(columns,box,reversal,low,line):
    """Verified complete P&F phases must be supplied by caller (PDF pp.18–19)."""
    if not (columns>0 and box>0 and reversal>0 and 0<low<=line): raise ValueError('Invalid count')
    effect=columns*box*reversal
    return [low+effect,(low+line)/2+effect,line+effect]

def scan(bars, frame, daily=None, s=Settings()):
    """Chronological finite-state range detection; a terminal candidate cannot refresh."""
    if frame not in ('daily','weekly','monthly'): raise ValueError('Unsupported timeframe')
    if s.base_bars<6 or not 0<s.touch_fraction<.5 or not 0<s.max_width<1 or not 0<s.low_volume<1<s.high_volume or not 0<s.low_spread<1<s.high_spread or s.max_age<1 or s.entry_risk_fraction<0: raise ValueError('Invalid parameters')
    if len(bars)<s.base_bars+7: return {'status':'unavailable','reason':'Insufficient completed periods','timeframe':frame}
    if any(a[0]>=b[0] for a,b in zip(bars,bars[1:])) or any(len(b)!=6 or b[5] is None or not all(isfinite(x) and x>0 for x in b[1:]) or not b[3]<=min(b[1],b[4])<=max(b[1],b[4])<=b[2] for b in bars):
        return {'status':'unavailable','reason':'Invalid or missing OHLCV','timeframe':frame}
    base=None; spring=None; sos=None; confirmed=None; terminal=-1; last=None
    for i,b in enumerate(bars):
        if i<s.base_bars+5: continue
        d,o,h,l,c,v=b
        if confirmed is not None:
            if l<=confirmed['invalidation']: confirmed.update(status='invalidated',reason='Frozen invalidation touched')
            elif h>confirmed['entry_zone_high'] or i-confirmed['index']>s.max_age: confirmed.update(status='expired',reason='Frozen entry zone exceeded or age limit passed')
            else:
                confirmed['status']='within_entry_zone' if c>=confirmed['entry_trigger'] else 'approaching_entry'
            if confirmed['status'] in ('invalidated','expired'):
                last=confirmed; terminal=i; confirmed=base=spring=sos=None
            continue
        if base is None:
            start=i-s.base_bars
            if start<=terminal: continue
            w=bars[start:i]; floor=min(x[3] for x in w); ceiling=max(x[2] for x in w); width=ceiling-floor
            if not 0<width<=floor*s.max_width: continue
            touches=[j for j,x in enumerate(w) if x[3]<=floor+s.touch_fraction*width]
            tops=[j for j,x in enumerate(w) if x[2]>=ceiling-s.touch_fraction*width]
            if len(touches)<2 or touches[-1]-touches[0]<2 or len(tops)<2 or tops[-1]-tops[0]<2: continue
            prior=bars[start-5:start]
            change=(prior[-1][4]-prior[0][4])/prior[0][4]
            if abs(change)<.03: continue
            base={'support':floor,'resistance':ceiling,'range_known':w[-1][0],'context':'accumulation hypothesis' if change<0 else 'reaccumulation hypothesis'}
            spring=sos=None
        floor=base['support']; ceiling=base['resistance']; width=ceiling-floor
        if i>next((j for j in range(i,-1,-1) if bars[j][0]==base['range_known']),i)+s.base_bars*3 or (spring and c<floor) or (sos and c<ceiling) or (spring and l<=spring[3]):
            last=dict(base,status='invalidated',reason='Range hypothesis failed or aged',timeframe=frame)
            terminal=i; base=spring=sos=None; continue
        prior=bars[i-5:i]; vol=median(x[5] for x in prior); spread=median(x[2]-x[3] for x in prior)
        if spread<=0: continue
        vr=v/vol; sr=(h-l)/spread
        if spring is None and sos is None and l<floor<=c<=ceiling:
            spring=b; last=dict(base,status='approaching_confirmation',formation_date=d,setup='Spring awaiting test',timeframe=frame); continue
        setup=None; stop=None
        if spring and not sos and spring[3]<l<=floor+s.touch_fraction*width and c>=floor and v<spring[5] and vr<=s.low_volume and sr<=s.low_spread:
            setup='Spring and test'; stop=spring[3]
        elif sos is None and c>ceiling and c>prior[-1][4] and vr>=s.high_volume and sr>=s.high_spread:
            sos=b; last=dict(base,status='approaching_confirmation',formation_date=d,setup='SOS awaiting LPS',timeframe=frame); continue
        elif sos and l<=ceiling+s.touch_fraction*width and c>=ceiling and v<sos[5] and vr<=s.low_volume and sr<=s.low_spread:
            setup='SOS and LPS'; stop=l
        if setup and stop<c:
            confirmed=dict(base,status='within_entry_zone',setup=setup,timeframe=frame,formation_date=(spring or sos)[0],confirmation_date=d,entry_trigger=c,invalidation=stop,entry_zone_high=c+s.entry_risk_fraction*(c-stop),volume_ratio=vr,spread_ratio=sr,signal_ohlcv=dict(date=d,timeframe=frame,open=o,high=h,low=l,close=c,volume=v),index=i,source_pages=[6,7,8,9,13,14,16,17],full_wyckoff_qualified=False,nine_tests={'1':'unknown','2':'unknown','3':'partial','4':'unknown','5':'unknown','6':'unknown','7':'unknown','8':'range hypothesis','9':'unknown'},reason='Experimental candidate; market turn and all nine buying tests not verified')
            last=confirmed
        elif base and last is None: last=dict(base,status='developing',timeframe=frame,reason='Range hypothesis without confirmation')
    result=confirmed or last or {'status':'no_setup','timeframe':frame,'reason':'No causal range and confirmation'}
    if confirmed and daily:
        for x in daily:
            if x[0]<=confirmed['confirmation_date']: continue
            if x[3]<=confirmed['invalidation']:
                result.update(status='invalidated',reason='Frozen stop touched by subsequent daily session'); break
            if x[2]>confirmed['entry_zone_high']:
                result.update(status='expired',reason='Frozen entry zone exceeded by subsequent daily session'); break
            result['status']='within_entry_zone' if x[4]>=confirmed['entry_trigger'] else 'approaching_entry'
    if result.get('status') in ('within_entry_zone','approaching_entry'):
        result['candidate_lifecycle']=result['status']; result['status']='research_candidate'
    result.pop('index',None)
    return result
