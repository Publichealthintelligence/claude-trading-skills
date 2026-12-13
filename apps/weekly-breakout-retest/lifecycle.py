"""Causal lifecycle for long-side opportunities. Not a return forecast."""
from statistics import median
from math import isfinite

VERSION='lifecycle-v1'
PRIORITY={'entry confirmed and actionable':6,'valid retest or secondary entry':5,
          'approaching entry zone':4,'awaiting confirmation':3,'developing setup':2,
          'early accumulation':1,'entry missed':0,'overextended':0,'setup invalidated':0}
ELIGIBLE=frozenset(k for k,v in PRIORITY.items() if v>=3)

def ranking(item):
    return (PRIORITY.get(item.get('state'),-1),item.get('opportunity_score') or 0)

def positive(v):
    return isinstance(v,(int,float)) and isfinite(v) and v>0

def classify(item,daily,volumes,*,as_of=None):
    """Use only data known at cutoff; daily high/low cannot establish intrabar order."""
    x=dict(item)
    ev=dict(x.get('evidence') or {})
    signal=x.get('signal_week')
    known=max(d for d in (signal,ev.get('first_alert')) if d) if signal or ev.get('first_alert') else None
    history=[b for b in daily if not as_of or b.day<=as_of]
    if not history:
        return None
    latest=history[-1]
    if known and known>latest.day:
        return None
    stop=x.get('invalidation')
    entry=ev.get('entry_confirmation_close')
    mode='confirmation close' if positive(entry) else 'breakout trigger'
    if not positive(entry):
        entry=x.get('trigger') or ev.get('original_trigger') or x.get('confirmation_high')
    # Never derive a trigger just from a bullish chart or a rolling watchlist.
    confirmed=positive(entry) and bool(known) and any(b.day==known for b in history)
    state='early accumulation' if 'accumulation' in x.get('family','') else 'developing setup'
    reason='No independently dated entry confirmation'
    before=[b for b in history if known and b.day<=known]
    later=[b for b in history if known and b.day>known]
    ranges=[max(b.high-b.low,abs(b.high-a.close),abs(b.low-a.close)) for a,b in zip(before[-21:],before[-20:])] if len(before)>=21 else [max(b.high-b.low,abs(b.high-a.close),abs(b.low-a.close)) for a,b in zip(before,before[1:])]
    atr=median(ranges) if ranges else None
    # An entry zone is frozen at confirmation; capped to prevent wide volatility
    # from authorising arbitrary chasing. Provisional rules, not fitted parameters.
    zone_low=zone_high=None
    first_cross=None
    excursion=None
    if confirmed and positive(stop) and entry>stop and positive(atr):
        tolerance=min(.04*entry,max(.005*entry,.75*atr))
        zone_low=max(stop,entry-tolerance)
        zone_high=entry+tolerance
        crossed=[b for b in later if b.high>=entry]
        first_cross=known if mode=='confirmation close' else (crossed[0].day if crossed else None)
        excursion=max([b.high for b in later]+[entry])
        breached=any(b.low<=stop for b in later) or latest.close<=stop
        risk=(latest.close-stop)/latest.close
        if breached:
            state,reason='setup invalidated','Structural stop reached after confirmation'
        elif excursion>zone_high and first_cross:
            state,reason='overextended','Original entry zone exceeded; require a genuinely new retest'
        elif latest.close>zone_high:
            state,reason='overextended','Latest close above frozen entry zone'
        elif first_cross and (latest.close<zone_low or len(later)>5):
            state,reason='entry missed','Entry reached but no longer fresh within the original zone'
        elif risk>.12:
            state,reason='developing setup','Current structural risk exceeds provisional 12% cap'
        elif first_cross and zone_low<=latest.close<=zone_high:
            secondary=('retest' in x.get('family','') or 'absorption' in x.get('family',''))
            state='valid retest or secondary entry' if secondary else 'entry confirmed and actionable'
            reason='Dated confirmation, intact stop and price within frozen entry zone'
        elif not first_cross and len(later)>20:
            state,reason='developing setup','Untriggered confirmation older than 20 completed sessions; require new confirmation'
        elif latest.close>=zone_low:
            state,reason='awaiting confirmation','Entry zone reached; breakout trigger not yet touched'
        elif entry-latest.close<=min(.06*entry,2*atr):
            state,reason='approaching entry zone','Within two confirmation-date daily ranges of trigger'
        else:
            state,reason='developing setup','Price not yet close enough to entry'
    elif positive(stop) and latest.close<=stop:
        state,reason='setup invalidated','Latest close at or below structural stop'
    elif confirmed:
        reason='Missing or inconsistent stop or volatility evidence'
    # A target is a prior observable swing high above current price, not a
    # promised return. No target is invented for stocks in price discovery.
    pivots=[b.high for i,b in enumerate(history[:-2]) if i>=2 and b.high>=max(t.high for t in history[i-2:i+3])]
    resistance=min((h for h in pivots if h>latest.close),default=None)
    risk_amount=latest.close-stop if positive(stop) and latest.close>stop else None
    upside=resistance-latest.close if resistance else None
    rr=upside/risk_amount if upside is not None and risk_amount else None
    distance=(latest.close-entry)/entry*100 if confirmed else None
    distance_atr=abs(latest.close-entry)/atr if confirmed and positive(atr) else None
    vol=[volumes.get(b.day) for b in history[-20:]]
    turnover=median([b.close*v for b,v in zip(history[-20:],vol)]) if len(vol)==20 and all(isinstance(v,(int,float)) and isfinite(v) and v>=0 for v in vol) else None
    quality=x.get('score') or 0
    rv=x.get('volume_ratio')
    align=sum(1 for p in ('weekly','monthly','quarterly') if (x.get('context') or {}).get(p,{}).get('confirmed'))
    points={'structure':min(25,max(0,quality/4)),
            'proximity':max(0,25-10*distance_atr) if distance_atr is not None else 0,
            'freshness':max(0,15-2*len(later)) if confirmed else 0,
            'risk':max(0,15-100*risk_amount/latest.close) if risk_amount else 0,
            'reward':min(10,5*rr) if rr is not None else 0,
            'volume':min(5,2.5*rv) if isinstance(rv,(int,float)) and isfinite(rv) and rv>=0 else 0,
            'alignment':5*align/3}
    x.update(state=state,previous_state=x.get('state'),lifecycle_version=VERSION,
        opportunity_score=round(sum(points.values()),2),opportunity_components=points,
        eligible=state in ELIGIBLE,actionable=state in ('entry confirmed and actionable','valid retest or secondary entry'),entry_trigger=entry if confirmed else None,
        entry_mode=mode if confirmed else None,entry_zone_low=zone_low,entry_zone_high=zone_high,
        confirmation_date=known if confirmed else None,market_date=latest.day,latest_close=latest.close,
        sessions_since_confirmation=len(later) if confirmed else None,
        first_trigger_date=first_cross,maximum_high_since_confirmation=excursion,
        confirmation_atr=atr,distance_from_entry_pct=distance,distance_atr=distance_atr,
        risk_pct=100*risk_amount/latest.close if risk_amount else None,
        nearest_resistance=resistance,remaining_upside_pct=100*upside/latest.close if upside is not None else None,
        reward_risk=rr,median_daily_turnover=turnover,lifecycle_reason=reason)
    return x
