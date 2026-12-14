"""Independent causal weekly support retest gate for the hosted scanner."""
from hashlib import sha256
from statistics import median
from math import isfinite
from scanner import aggregate, week
from lifecycle import classify, ranking, ELIGIBLE
from signal_ohlcv import SignalCandles

VERSION = 'weekly-support-v2'

def _volume(bars, volumes):
    values = [volumes.get(b.day) for b in bars]
    return sum(values) if values and all(isinstance(v, (int, float)) and isfinite(v) and v >= 0 for v in values) else None

def detect(daily, volumes, weekly_cutoff, market_cutoff, source=None, context=None):
    """Completed daily candles only; current exchange week can be provisional.
    Support and tolerances are fixed using candles strictly before the retest.
    Numerical defaults are conservative hypotheses, not fitted market laws.
    """
    daily = [b for b in daily if b.day <= market_cutoff]
    if not daily or daily[-1].day != market_cutoff:
        return []
    weeks = aggregate(daily)
    groups = {}
    for b in daily:
        groups.setdefault(week(b.day), []).append(b)
    if len(weeks) < 13:
        return []
    latest = daily[-1]
    evidence_index = SignalCandles(daily, volumes, weekly_cutoff=weekly_cutoff)
    results = []
    # Only the latest completed week and the developing week can qualify.
    for j in range(max(12, len(weeks)-2), len(weeks)):
        bar = weeks[j]
        if bar.day < weekly_cutoff:
            continue
        complete = bar.day <= weekly_cutoff
        prior = weeks[:j]
        atr = median(max(b.high-b.low, abs(b.high-a.close), abs(b.low-a.close))
                     for a,b in zip(prior[-15:], prior[-15:][1:]))
        if atr <= 0 or bar.high <= bar.low:
            continue
        width = bar.high-bar.low
        recovery = (bar.close-bar.low)/width
        wick = (min(bar.open,bar.close)-bar.low)/width
        prev = prior[-1]
        engulf = prev.close < prev.open and bar.open <= prev.close and bar.close > prev.open
        rejection = recovery >= .55 and (wick >= .30 or engulf)
        # A confirmed swing low needs a right-hand completed neighbour before
        # departure. The earliest crossing establishes the departure.
        for i in range(max(1,j-156), j-2):
            base = weeks[i]
            support = base.low
            if support <= 0 or not (support <= weeks[i-1].low and support < weeks[i+1].low):
                continue
            band = min(.025*support,.35*atr)
            sweep = min(.04*support,.60*atr)
            upper = support+min(.04*support,.50*atr)
            expansion = support+min(.06*support,.75*atr)
            departure_threshold = support+max(.08*support,1.5*atr)
            departure = next((k for k in range(i+1,j) if weeks[k].close >= departure_threshold),None)
            if departure is None:
                continue
            # Require a completed intervening week entirely above the original
            # support band, not merely a transient bounce within that band.
            if not any(b.low > support+band for b in weeks[departure:j]):
                continue
            # Original support must not have failed or already been retested
            # after the departure. A later independent swing can establish a new origin.
            if any(b.close < support-sweep for b in weeks[i+1:j]):
                continue
            if any(b.low <= support+band for b in weeks[departure+1:j]):
                continue
            if prev.low <= support+band and departure < j-1:
                continue
            if not support-sweep <= bar.low <= support+band:
                continue
            if not rejection or not support <= bar.close <= upper:
                continue
            if not support <= latest.close <= upper:
                continue
            session_bars = groups[week(bar.day)]
            touch = next(b for b in session_bars if b.low <= support+band)
            subsequent = [b for b in daily if b.day > touch.day]
            # Same-day OHLC cannot establish whether its high preceded the touch.
            # Fail closed on ambiguous excursions instead of recommending a
            # potentially already-consumed entry. Never renew from a daily pullback.
            if touch.high > expansion or any(b.high > expansion for b in subsequent):
                continue
            if any(b.low < support-sweep for b in subsequent):
                continue
            stop = min(bar.low, support-sweep)
            if stop >= latest.close or (latest.close-stop)/latest.close > .12:
                continue
            if any(b.low <= stop for b in daily if b.day > bar.day):
                continue
            volume = _volume(session_bars,volumes)
            baseline = [_volume(groups[week(b.day)],volumes) for b in prior[-12:]]
            # Compare daily average volume, including a partial current week.
            means = [v/len(groups[week(b.day)]) for v,b in zip(baseline,prior[-12:]) if v is not None]
            normal = median(means) if len(means)==12 else None
            rv = volume/len(session_bars)/normal if volume is not None and normal else None
            signal = evidence_index.get(bar.day) if complete else dict(timeframe='weekly',date=bar.day,
                open=bar.open,high=bar.high,low=bar.low,close=bar.close,volume=volume,
                volume_sessions=sum(volumes.get(b.day) is not None for b in session_bars),
                expected_sessions=len(session_bars),volume_status='partial week',lower_wick_pct=100*wick,
                closing_position_pct=100*recovery)
            item = dict(family='weekly support retest rejection',state='confirmed reclaim' if complete else 'developing rejection',
                signal_week=bar.day,origin_week=base.day,support=support,invalidation=stop,trigger=None,
                score=100*(.6*recovery+.4*min(1,wick/.5)),volume_ratio=rv,signal_ohlcv=signal,
                context=context or {},candle_source=source,rejection='bullish engulfing' if engulf else 'lower wick rejection',
                evidence=dict(timeframe='weekly',support_week=base.day,departure_week=weeks[departure].day,
                    departure_close=weeks[departure].close,retest_date=touch.day,weekly_atr=atr,
                    support_zone_low=support-sweep,support_zone_high=support+band,
                    entry_ceiling=upper,expansion_ceiling=expansion,weekly_complete=complete,
                    **({'entry_confirmation_close':bar.close} if complete else {})))
            result = classify(item,daily,volumes,as_of=market_cutoff)
            if result is None:
                continue
            # Entry eligibility is anchored to support, not the rejection close.
            # Never revive a consumed entry simply because price falls back.
            state = 'entry confirmed and actionable' if complete else 'awaiting confirmation'
            entry = bar.close if complete else None
            distance = 100*(latest.close-support)/support
            result.update(lifecycle_version=VERSION,weekly_support_validated=True,
                weekly_retest_stage='confirmed weekly rejection' if complete else 'developing weekly rejection',
                state=state,eligible=True,actionable=complete,entry_trigger=entry,
                entry_mode='weekly rejection close' if complete else 'await weekly close',
                entry_zone_low=support,entry_zone_high=upper,confirmation_date=bar.day if complete else None,
                first_trigger_date=bar.day if complete else None,sessions_since_trigger=sum(b.day>bar.day for b in daily) if complete else None,
                distance_from_zone_pct=0,distance_from_zone_atr=0,distance_from_support_pct=distance,
                opportunity_id=sha256(repr((VERSION,base.day,touch.day,support)).encode()).hexdigest()[:24],
                opportunity_score=round(60*max(0,1-(latest.close-support)/(upper-support))+25*recovery+15*min(1,wick/.5),2),
                opportunity_components={'support_proximity':60*max(0,1-(latest.close-support)/(upper-support)),
                    'rejection_recovery':25*recovery,'lower_wick':15*min(1,wick/.5)},
                lifecycle_reason='Fresh rejection at independently established weekly support; price remains within frozen support zone'
                    if complete else 'Developing weekly rejection at prior support; wait for the completed weekly candle')
            results.append(result)
    # Prefer the newest rejection for the same support; avoid duplicate listing signals.
    if not results:
        return []
    return [max(results,key=lambda x:(x['signal_week'],ranking(x),x['opportunity_score']))]

def archive_legacy(items):
    """Keep original family evidence but never qualify without the weekly gate."""
    return [dict(x, archived_state=x.get('state'),state='developing setup' if x.get('state') in ELIGIBLE else x.get('state'),
        eligible=False,actionable=False,lifecycle_version=VERSION,weekly_support_validated=False,
        lifecycle_reason='Historical pattern evidence only; independent weekly support retest required') for x in items]
