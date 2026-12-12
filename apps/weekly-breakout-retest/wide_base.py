"""Causal wide-base accumulation detector, independent of legacy HIVE/retest."""
from collections import defaultdict
from datetime import date
from statistics import median
from scanner import Candle, aggregate

WINDOWS = (52, 78, 104, 156)


def period_key(day, months):
    d = date.fromisoformat(day)
    return d.year, (d.month - 1) // months


def completed_periods(daily, months, next_session):
    """Exclude truncated first and unfinished final periods, using only session dates."""
    groups = defaultdict(list)
    for bar in daily:
        groups[period_key(bar.day, months)].append(bar)
    parts = list(groups.values())
    if not parts:
        return []
    if not next_session or period_key(parts[-1][-1].day, months) == period_key(next_session, months):
        parts.pop()
    return [Candle(p[-1].day, p[0].open, max(x.high for x in p),
                   min(x.low for x in p), p[-1].close) for p in parts[1:]]


def ema(values, n):
    out = [values[0]]
    alpha = 2 / (n + 1)
    for v in values[1:]:
        out.append(alpha * v + (1 - alpha) * out[-1])
    return out


def bullish_context(bars, n, slope_lag):
    if len(bars) < n + slope_lag:
        return dict(confirmed=False, reason='insufficient completed periods', periods=len(bars))
    closes = [b.close for b in bars]
    avg = ema(closes, n)
    return dict(confirmed=closes[-1] > avg[-1] and avg[-1] > avg[-1-slope_lag]
                and closes[-1] > closes[-1-slope_lag],
                close=closes[-1], ema=avg[-1],
                ema_change_pct=100*(avg[-1]/avg[-1-slope_lag]-1),
                completed_period=bars[-1].day)


def segment_floor(bars):
    lows = sorted(b.low for b in bars)
    return median(lows[:max(2, len(lows)//3)])


def evaluate_wide_base(daily, volume, next_session):
    weekly = aggregate(daily)
    if len(weekly) < min(WINDOWS):
        return dict(status='insufficient history', reason='At least 52 complete weekly candles required')
    monthly = completed_periods(daily, 1, next_session)
    quarterly = completed_periods(daily, 3, next_session)
    context = dict(weekly=bullish_context(weekly, 13, 4),
                   monthly=bullish_context(monthly, 6, 2),
                   quarterly=bullish_context(quarterly, 3, 2))
    if not all(x['confirmed'] for x in context.values()):
        return dict(status='higher timeframe unconfirmed', context=context)
    latest = weekly[-1]
    span = latest.high - latest.low
    if not span:
        return dict(status='no rejection evidence', context=context)
    position = (latest.close-latest.low)/span
    wick = (min(latest.open, latest.close)-latest.low)/span
    if latest.open-latest.close >= .5*span and position <= .35:
        return dict(status='bearish latest week', context=context)
    candidates = []
    for n in WINDOWS:
        if len(weekly) < n+1:
            continue
        # Use only earlier weeks to establish the support curve.
        base = weekly[-n-1:-1]
        segments = [base[i*n//6:(i+1)*n//6] for i in range(6)]
        floors = [segment_floor(x) for x in segments]
        trough = min(range(6), key=floors.__getitem__)
        if trough not in (1, 2, 3):
            continue
        bottom = floors[trough]
        if floors[0] < 1.08*bottom or floors[-1] < 1.12*bottom:
            continue
        if not (floors[-1] > floors[-2] > floors[-3]):
            continue
        if latest.close <= floors[-1] or latest.low < .97*floors[-1]:
            continue
        # Recent support must not be declining substantially.
        if min(x.low for x in base[-8:]) < .98*min(x.low for x in base[-16:-8]):
            continue
        prior_high = max(x.high for x in base[-6:])
        local_support = max(floors[-1], min(x.low for x in base[-6:]))
        recovery = latest.low <= 1.05*local_support and latest.close > local_support
        rejection = position >= .60 and (wick >= .25 or
                    (latest.close-latest.open)/span >= .40)
        if recovery and rejection and latest.low >= .97*local_support:
            state = 'bullish retest'
        elif latest.close > prior_high:
            state = 'breakout confirmed'
        else:
            state = 'structure watchlist'
        # Use per-session volume so shortened weeks do not artificially depress ratios.
        by_week = defaultdict(list)
        from scanner import week
        for bar in daily:
            by_week[week(bar.day)].append(volume.get(bar.day))
        def av(bar):
            vals = by_week[week(bar.day)]
            return sum(vals)/len(vals) if vals and all(x is not None for x in vals) else None
        recent = [av(x) for x in weekly[-11:]]
        ratio = None
        if len(recent)==11 and all(x is not None for x in recent) and median(recent[:-1]) > 0:
            ratio = recent[-1]/median(recent[:-1])
        score = 100*(floors[-1]/bottom-1) + 20*position + 10*min(ratio or 0, 3)
        candidates.append(dict(status='matched', setup_family='wide weekly base',
            entry_state=state, base_weeks=n, base_start=base[0].day, base_end=base[-1].day,
            segment_supports=floors, trough_segment=trough+1, support=local_support,
            closing_position_pct=100*position, lower_wick_pct=100*wick,
            volume_ratio=ratio, weekly_ohlc=latest, latest_close=latest.close,
            trigger=latest.high if state=='bullish retest' else None,
            invalidation=latest.low if state=='bullish retest' else local_support,
            context=context, score=score))
    if not candidates:
        return dict(status='no qualifying wide base', context=context)
    order = {'bullish retest': 2, 'breakout confirmed': 1, 'structure watchlist': 0}
    return max(candidates, key=lambda x: (order[x['entry_state']], x['score'], x['base_weeks']))
