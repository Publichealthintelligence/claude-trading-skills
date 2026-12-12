"""Weekly displacement, base retest and rejection rules."""
from dataclasses import dataclass
from statistics import median

from scanner import aggregate, week, bearish_week


@dataclass(frozen=True)
class Rules:
    candidate_weeks: int = 3
    prior_highs: int = 1
    breakout_min_age: int = 6
    breakout_max_age: int = 26
    resistance_weeks: int = 6
    body_multiple: float = 1.25
    breakout_close_position: float = .70
    advance: float = .20
    pullback: float = .12
    consolidation_weeks: int = 4
    consolidation_range: float = .12
    support_nearby: float = .04
    undercut: float = .04
    wick: float = .55
    strong_close: float = .85
    volume_weeks: int = 10
    volume_multiple: float = 1.04
    require_gap: bool = False


# Price ratios are displayed as percentages in the form.
PARAMETERS = {
    'candidate_weeks': ('Recent weeks to scan', 1, 8, 'weeks'),
    'breakout_min_age': ('Minimum breakout age', 2, 40, 'weeks'),
    'breakout_max_age': ('Maximum breakout age', 3, 40, 'weeks'),
    'resistance_weeks': ('Resistance and body lookback', 2, 16, 'weeks'),
    'body_multiple': ('Breakout body vs median', 0.1, 10, '×'),
    'breakout_close_position': ('Breakout minimum close position', 0, 100, '%'),
    'advance': ('Minimum advance above resistance', 0, 300, '%'),
    'pullback': ('Minimum pullback from peak', 0, 95, '%'),
    'consolidation_weeks': ('Consolidation length', 2, 12, 'weeks'),
    'consolidation_range': ('Maximum consolidation close spread', 0, 100, '%'),
    'support_nearby': ('Old breakout support tolerance', 0, 25, '%'),
    'undercut': ('Maximum support undercut', 0, 25, '%'),
    'wick': ('Minimum lower wick share', 0, 100, '%'),
    'strong_close': ('Rejection minimum close position', 0, 100, '%'),
    'prior_highs': ('Previous weekly highs the close must clear', 1, 3, 'weeks'),
    'volume_weeks': ('Volume baseline lookback', 2, 26, 'weeks'),
    'volume_multiple': ('Minimum volume vs baseline', 0.1, 20, '×'),
}


def parse_rules(values, require_gap=False):
    if not isinstance(values, dict) or set(values) - PARAMETERS.keys():
        raise ValueError('Invalid scanner settings.')
    parsed = {}
    for key, value in values.items():
        label, lo, hi, unit = PARAMETERS[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi:
            raise ValueError(f'{label} must be between {lo} and {hi}.')
        if unit == 'weeks' and int(value) != value:
            raise ValueError(f'{label} must be a whole number.')
        parsed[key] = int(value) if unit == 'weeks' else value / 100 if unit == '%' else value
    rules = Rules(**parsed, require_gap=require_gap)
    if rules.breakout_min_age > rules.breakout_max_age:
        raise ValueError('Minimum breakout age must be at most the maximum.')
    if rules.breakout_max_age <= rules.consolidation_weeks + 1:
        raise ValueError('Maximum breakout age must leave time for an advance before consolidation.')
    return rules


def evaluate(daily, session_volume, rules=Rules()):
    weekly = aggregate(daily)
    required = max(rules.breakout_min_age + rules.resistance_weeks + 1, rules.consolidation_weeks + 2,
                   rules.volume_weeks + 1)
    if len(weekly) < required:
        return {'status': 'insufficient data', 'reason': 'Not enough complete weeks for breakout and retest.'}
    if bearish_week(weekly[-1]):
        return {'status': 'failed screen', 'reason': 'Latest weekly candle shows decisive bearish selling'}
    by_week = {}
    for candle in daily:
        by_week.setdefault(week(candle.day), []).append(session_volume.get(candle.day))

    def average(day):
        values = by_week[week(day)]
        return sum(values) / len(values) if all(x is not None for x in values) else None

    diagnostics = []
    for end in range(len(weekly) - 1, max(required - 2, len(weekly) - rules.candidate_weeks - 1), -1):
        rejection = weekly[end]
        base = weekly[end - rules.consolidation_weeks:end]
        width = rejection.high - rejection.low
        close_spread = max(x.close for x in base) / min(x.close for x in base) - 1
        wick = (min(rejection.open, rejection.close) - rejection.low) / width if width else 0
        position = (rejection.close - rejection.low) / width if width else 0
        diagnostics.append(dict(week=rejection.day, compression=close_spread, wick=wick,
                                close_position=position, previous_high=base[-1].high,
                                required_close_above=max(x.high for x in weekly[end - rules.prior_highs:end])))
        diagnostic = diagnostics[-1]
        classic = wick >= rules.wick and position >= rules.strong_close
        displacement = (rejection.day == weekly[-1].day and width > 0
                        and (rejection.close - rejection.open) / width >= .50
                        and position >= .70)
        if (close_spread > rules.consolidation_range or rejection.close <= rejection.open or
                not (classic or displacement) or rejection.close <= diagnostic['required_close_above']):
            diagnostic['stage'] = 'consolidation or rejection candle'
            continue

        for i in range(max(rules.resistance_weeks, end - rules.breakout_max_age),
                       end - rules.breakout_min_age + 1):
            breakout = weekly[i]
            prior = weekly[i - rules.resistance_weeks:i]
            resistance = max(prior, key=lambda bar: bar.high)
            size = median(abs(x.close - x.open) for x in prior)
            span = breakout.high - breakout.low
            if (not span or not size or breakout.close <= resistance.high
                    or breakout.close - breakout.open < size * rules.body_multiple
                    or (breakout.close - breakout.low) / span < rules.breakout_close_position):
                continue
            # The advance high must precede the entire consolidation.
            advance_bars = weekly[i + 1:end - rules.consolidation_weeks]
            if not advance_bars:
                continue
            peak = max(advance_bars, key=lambda bar: bar.high)
            advance = peak.high / resistance.high - 1
            pullback = 1 - rejection.low / peak.high
            if advance < rules.advance or pullback < rules.pullback:
                continue

            supports = [(resistance.high, resistance.day, 'former resistance')] if any(
                abs(x.low / resistance.high - 1) <= rules.support_nearby for x in base) else []
            for j in range(end - rules.consolidation_weeks, end - 1):
                candidate = weekly[j]
                if candidate.low <= min(weekly[j - 1].low, weekly[j + 1].low):
                    supports.append((candidate.low, candidate.day, 'consolidation swing low'))
            valid = [s for s in supports if s[0] * (1 - rules.undercut) <= rejection.low <= s[0]
                     and rejection.close > s[0]]
            if not valid:
                continue
            support, support_day, support_type = max(valid, key=lambda item: item[1])
            if any(x.low < rejection.low or x.close <= support for x in weekly[end + 1:]):
                diagnostic['stage'] = 'subsequent support invalidation'
                continue
            gap = next(((weekly[j - 2].high, weekly[j].low, weekly[j].day)
                        for j in (i, i + 1) if j >= 2 and weekly[j].low > weekly[j - 2].high), None)
            if rules.require_gap and not gap:
                continue
            previous_volumes = [average(x.day) for x in weekly[end - rules.volume_weeks:end]]
            actual = average(rejection.day)
            baseline = (median(previous_volumes) if len(previous_volumes) == rules.volume_weeks
                        and None not in previous_volumes else None)
            ratio = actual / baseline if actual is not None and baseline else None
            status = ('volume unverified' if ratio is None else 'below volume threshold'
                      if ratio < rules.volume_multiple else 'matched')
            diagnostic['stage'] = status
            return dict(status=status, rejection_week=rejection.day, weekly_ohlc=rejection, rejection_pattern='pin bar' if classic else 'bullish displacement',
                        breakout_week=breakout.day, resistance=resistance.high,
                        resistance_date=resistance.day, breakout_body_multiple=(breakout.close - breakout.open) / size,
                        advance_high=peak.high, advance_week=peak.day,
                        advance_pct=100 * advance, pullback_pct=100 * pullback,
                        consolidation=base, consolidation_pct=100 * close_spread, support=support,
                        support_week=support_day, support_type=support_type,
                        undercut_pct=100 * (1 - rejection.low / support), wick_pct=100 * wick,
                        close_position_pct=100 * position, previous_high=base[-1].high,
                        highs_cleared=sum(rejection.close > x.high for x in base[-3:]),
                        volume_per_session=actual, baseline_volume_per_session=baseline,
                        volume_ratio=ratio, gap=gap, invalidation=rejection.low, diagnostics=diagnostics)
        diagnostic['stage'] = 'no qualifying breakout, advance and confirmed support sequence'
    return dict(status='failed screen', diagnostics=diagnostics)
