"""Auditable OHLC rules for the weekly reversal watchlist."""
from collections import defaultdict
from datetime import date
from statistics import mean
from typing import NamedTuple


class Candle(NamedTuple):
    day: str
    open: float
    high: float
    low: float
    close: float


class Pattern(NamedTuple):
    formed: int
    trigger: float
    stop: float
    kind: str
    candles: list[Candle]


def week(day):
    return date.fromisoformat(day).isocalendar()[:2]


def aggregate(bars):
    grouped = defaultdict(list)
    for bar in bars:
        grouped[week(bar.day)].append(bar)
    return [
        Candle(part[-1].day, part[0].open, max(x.high for x in part),
               min(x.low for x in part), part[-1].close)
        for part in grouped.values()
    ]


def daily_pattern(bars, low_index):
    low = bars[low_index].low
    for i in range(max(low_index, 3), min(len(bars), low_index + 13)):
        first, previous, bar = bars[i - 2:i + 1]
        width = bar.high - bar.low
        recovery = (bar.close - bar.low) / width if width else 0
        if (first.close < first.open and previous.close < previous.open
                and previous.open < first.close and bar.close > bar.open
                and bar.close > previous.close and min(previous.low, bar.low) <= low * 1.035):
            gap = 'open below prior close'
            if previous.high < first.low:
                gap = 'full gap'
            elif previous.open < first.low:
                gap = 'open below prior low, ranges overlap'
            return Pattern(i, bar.high, min(previous.low, bar.low), 'HIVE sequence, ' + gap,
                           bars[i - 2:i + 1])
        if bar.low <= low * 1.025 and bar.low < previous.low < bar.close and recovery >= .60:
            return Pattern(i, bar.high, bar.low, 'daily sweep and reclaim', bars[i - 1:i + 1])
        if (bar.low <= low * 1.025 and bar.close > bar.open and recovery >= .67
                and (bar.open - bar.low) / width >= .22):
            return Pattern(i, bar.high, bar.low, 'bullish rejection candle', [bar])
        floor, top = min(previous.low, bar.low), max(previous.high, bar.high)
        if (i >= low_index + 3 and first.high >= low * 1.07 and floor > low * 1.015
                and top <= first.high and top / floor <= 1.065
                and floor >= low + .45 * (first.high - low)):
            return Pattern(i, first.high, floor, 'rebound and two session pause', bars[i - 2:i + 1])
    return None


def screen(bars):
    """Screen dated daily candles through an already verified exchange week end."""
    weekly = aggregate(bars)
    for j in range(len(weekly) - 1, max(7, len(weekly) - 4), -1):
        bar = weekly[j]
        prior = weekly[max(0, j - 16):j]
        if bar.high <= bar.low:
            continue
        supports = [(x, 'confirmed swing low') for i, x in enumerate(prior[1:-1], 1)
                    if x.low <= min(prior[i - 1].low, prior[i + 1].low)]
        supports.append((min(prior, key=lambda x: x.low), 'prior range floor'))
        supports = [(x, method) for x, method in supports
                    if .94 * x.low <= bar.low <= 1.04 * x.low and bar.close > x.low]
        if not supports or max(x.high for x in prior[-4:]) < bar.low * 1.08:
            continue
        base, method = min(supports, key=lambda pair: abs(pair[0].low - bar.low))
        confirmed = bar.day
        if (bar.close - bar.low) / (bar.high - bar.low) < .55:
            if j + 1 == len(weekly):
                continue
            following = weekly[j + 1]
            if following.low < bar.low or following.close <= max(bar.open, bar.close):
                continue
            confirmed = following.day
        low_index = min((i for i, x in enumerate(bars) if week(x.day) == week(bar.day)),
                        key=lambda i: bars[i].low)
        result = dict(weekly=bar, support=base, support_method=method, weekly_confirmed=confirmed,
                      kind='sweep and reclaim' if bar.low < base.low else 'support held',
                      weekly_invalidation=bar.low)
        primary_broken = any(x.low < bar.low for x in bars[low_index + 1:])
        pattern = daily_pattern(bars, low_index)
        if pattern is None:
            return dict(result, status='invalidated' if primary_broken else 'awaiting daily')
        later = bars[pattern.formed + 1:]
        crossings = [x.day for x in later if x.high > pattern.trigger]
        tighter = pattern.stop if pattern.stop > bar.low else None
        status = 'matched'
        if primary_broken:
            status = 'invalidated'
        elif crossings:
            status = 'already triggered'
        elif tighter is not None and any(x.low < tighter for x in later):
            status = 'invalidated'
        elif bars[-1].close >= pattern.trigger:
            status = 'at trigger'
        close = bars[-1].close
        upside = 100 * (pattern.trigger / close - 1)
        downside = 100 * (1 - bar.low / close)
        penalty = .75 if pattern.kind in {'daily sweep and reclaim', 'bullish rejection candle'} else 0
        return dict(result, status=status, pattern=pattern.kind, daily=pattern.candles,
                    pattern_formed=bars[pattern.formed].day,
                    trigger=pattern.trigger,
                    trigger_identifiable=(pattern.candles[0].day if 'pause' in pattern.kind
                                          else bars[pattern.formed].day),
                    first_alert=max(confirmed, bars[pattern.formed].day),
                    first_crossing=crossings[0] if crossings else None,
                    daily_invalidation=tighter, upside_pct=upside, downside_pct=downside,
                    score=upside + .35 * downside + penalty)
    return {'status': 'failed screen'}


def trade_return(future, trigger, stop):
    """Return a net decimal result, or None if the order never triggered."""
    for i, bar in enumerate(future[:5]):
        if bar.open < stop:
            return None
        if bar.high > trigger:
            entry = max(bar.open, trigger)
            target = entry + 2 * (entry - stop)
            for j, active in enumerate(future[i:i + 10]):
                if j and (active.open <= stop or active.open >= target):
                    return active.open / entry - 1.002
                if active.low <= stop:
                    return stop / entry - 1.002
                if active.high >= target:
                    return target / entry - 1.002
            return future[i + 9].close / entry - 1.002
        if bar.low < stop:
            return None
    return None


def comparison(bars):
    first, previous, bar = bars[-3:]
    stop = aggregate(bars)[-1].low
    width = bar.high - bar.low
    if (not width or bar.low > stop * 1.025
            or max(x.high for x in bars[-20:-5]) < stop * 1.08):
        return None
    recovery = (bar.close - bar.low) / width
    hive = (first.close < first.open and previous.close < previous.open
            and previous.open < first.close and bar.close > bar.open and bar.close > previous.close)
    sweep = bar.low < previous.low < bar.close and recovery >= .60
    rejection = bar.close > bar.open and recovery >= .67 and (bar.open - bar.low) / width >= .22
    return (bar.high, stop) if hive or sweep or rejection else None


def history(bars, week_ends, price_floor):
    alerts, controls, seen = [], [], set()
    for i in range(59, len(bars) - 14):
        if bars[i].day not in week_ends or bars[i].close < price_floor:
            continue
        past, future = bars[:i + 1], bars[i + 1:i + 15]
        setup = screen(past)
        if setup['status'] == 'matched':
            key = (setup['weekly'].day, setup['trigger_identifiable'])
            if key not in seen:
                seen.add(key)
                alerts.append(trade_return(future, setup['trigger'], setup['weekly_invalidation']))
        elif setup['status'] == 'failed screen':
            setup = comparison(past)
            if setup:
                controls.append(trade_return(future, *setup))
    return alerts, controls


def summary(outcomes):
    trades = [value for value in outcomes if value is not None]
    return dict(alerts=len(outcomes), triggered=len(trades),
                profitable_pct=100 * sum(x > 0 for x in trades) / len(trades) if trades else None,
                net_mean_pct=100 * mean(trades) if trades else None,
                limited_evidence=len(trades) < 30)
