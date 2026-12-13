"""Causal lifecycle for long-side opportunities. Not a return forecast."""
from statistics import median
from math import isfinite
from hashlib import sha256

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
    since_trigger=None
    timeframe=(x.get('signal_ohlcv') or {}).get('timeframe') or ev.get('timeframe','weekly')
    pending_horizon={'daily':10,'weekly':20,'monthly':40,'quarterly':60}.get(timeframe,20)
    if confirmed and positive(stop) and entry>stop and positive(atr):
        tolerance=min(.04*entry,max(.005*entry,.75*atr))
        zone_low=max(stop,entry-tolerance)
        zone_high=entry+tolerance
        crossed=[b for b in later if b.high>=entry]
        observed=ev.get('first_crossing')
        first_cross=known if mode=='confirmation close' else min([d for d in (observed, crossed[0].day if crossed else None) if d and d<=latest.day],default=None)
        since_trigger=sum(b.day>first_cross for b in later) if first_cross else None
        trigger_delay=sum(b.day<=first_cross for b in later) if first_cross else None
        excursion=max([b.high for b in later]+[entry])
        breached=any(b.low<=stop for b in later) or latest.close<=stop
        risk=(latest.close-stop)/latest.close
        if breached:
            state,reason='setup invalidated','Structural stop reached after confirmation'
        elif first_cross and trigger_delay>pending_horizon:
            state,reason='entry missed','Trigger reached after the original confirmation expired'
        elif first_cross and first_cross<known:
            state,reason='entry missed','Trigger reached before all required confirmations were available'
        elif excursion>zone_high and first_cross:
            state='overextended' if latest.close>zone_high else 'entry missed'
            reason='Original entry zone exceeded; require a genuinely new retest'
        elif latest.close>zone_high:
            state,reason='overextended','Latest close above frozen entry zone'
        elif first_cross and (latest.close<zone_low or since_trigger>5):
            state,reason='entry missed','Entry reached but no longer fresh within the original zone'
        elif risk>.12:
            state,reason='developing setup','Current structural risk exceeds provisional 12% cap'
        elif first_cross and zone_low<=latest.close<=zone_high:
            secondary=('retest' in x.get('family','') or 'absorption' in x.get('family',''))
            state='valid retest or secondary entry' if secondary else 'entry confirmed and actionable'
            reason='Dated confirmation, intact stop and price within frozen entry zone'
        elif not first_cross and len(later)>pending_horizon:
            state,reason='developing setup','Untriggered confirmation outside its timeframe-specific lifetime; require new confirmation'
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
    recent=history[-252:]
    pivots=[b.high for i,b in enumerate(recent[:-2]) if i>=2 and b.high>=max(t.high for t in recent[i-2:i+3])]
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
            'freshness':max(0,15-2*(since_trigger if since_trigger is not None else len(later)/max(1,pending_horizon/10))) if confirmed else 0,
            'risk':max(0,15-100*risk_amount/latest.close) if risk_amount else 0,
            'reward':min(10,5*rr) if rr is not None else 0,
            'volume':min(5,2.5*rv) if isinstance(rv,(int,float)) and isfinite(rv) and rv>=0 else 0,
            'alignment':5*align/3}
    zone_distance=max(zone_low-latest.close,latest.close-zone_high,0) if zone_low is not None else None
    identity=sha256(repr((x.get('family'),x.get('origin_week'),known,entry,stop)).encode()).hexdigest()[:24] if confirmed else None
    x.update(opportunity_id=identity,state=state,previous_state=x.get('state'),lifecycle_version=VERSION,
        opportunity_score=round(sum(points.values()),2),opportunity_components=points,
        eligible=state in ELIGIBLE,actionable=state in ('entry confirmed and actionable','valid retest or secondary entry'),entry_trigger=entry if confirmed else None,
        entry_mode=mode if confirmed else None,entry_zone_low=zone_low,entry_zone_high=zone_high,
        confirmation_date=known if confirmed else None,market_date=latest.day,latest_close=latest.close,
        sessions_since_confirmation=len(later) if confirmed else None,
        first_trigger_date=first_cross,sessions_since_trigger=since_trigger,pending_horizon_sessions=pending_horizon,maximum_high_since_confirmation=excursion,
        confirmation_atr=atr,distance_from_entry_pct=distance,distance_atr=distance_atr,
        distance_from_zone_pct=100*zone_distance/latest.close if zone_distance is not None else None,
        distance_from_zone_atr=zone_distance/atr if zone_distance is not None and positive(atr) else None,
        risk_pct=100*risk_amount/latest.close if risk_amount else None,
        nearest_resistance=resistance,remaining_upside_pct=100*upside/latest.close if upside is not None else None,
        reward_risk=rr,median_daily_turnover=turnover,lifecycle_reason=reason)
    return x


def secondary_retest(original,daily,volumes):
    """A fresh daily support reclaim following a previously exceeded entry zone.
    No renewal merely because price returns; require an intervening advance,
    distinct completed bullish rejection, and intact original structure.
    """
    if original.get('state') not in ('entry missed','overextended'):
        return None
    entry=original.get('entry_trigger')
    upper=original.get('entry_zone_high')
    lower=original.get('entry_zone_low')
    stop=original.get('invalidation')
    first=original.get('first_trigger_date')
    if not all(positive(x) for x in (entry,upper,lower,stop)) or not first:
        return None
    after=[b for b in daily if b.day>max(first,original.get('confirmation_date') or first)]
    if len(after)<4 or any(b.low<=stop for b in after):
        return None
    for i in range(max(3,len(after)-5),len(after)):
        green,red=after[i],after[i-1]
        advance=after[:i-1]
        if len(advance)<2 or max(b.high for b in advance)<=upper or not any(b.close>upper for b in advance):
            continue
        if not lower<=green.low<=upper or green.close<=max(entry,green.open):
            continue
        span=green.high-green.low
        if span<=0 or (green.close-green.low)/span<.60:
            continue
        engulf=red.close<red.open and green.close>red.open
        wick=(green.open-green.low)/span>=.30
        if not (engulf or wick):
            continue
        new_stop=min(red.low,green.low) if engulf else green.low
        if new_stop<=stop:
            continue
        candidate=dict(family=original['family']+' secondary daily retest',state='confirmed reclaim',
            score=original.get('score'),signal_week=green.day,origin_week=original.get('origin_week'),
            support=entry,invalidation=new_stop,trigger=None,context=original.get('context'),
            candle_source=original.get('candle_source'),rejection='independent daily support reclaim',
            evidence=dict(timeframe='daily',entry_confirmation_close=green.close,
                original_opportunity_id=original.get('opportunity_id'),
                original_confirmation_date=original.get('confirmation_date'),
                original_trigger=entry,original_invalidation=stop,
                retest_date=green.day,intervening_high=max(b.high for b in advance)))
        result=classify(candidate,daily,volumes)
        if result and result['state']=='valid retest or secondary entry':
            return result
    return None
