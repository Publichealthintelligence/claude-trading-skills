"""Causal OHLC rules for the diary's bullish setups."""

from dataclasses import dataclass
from datetime import date, timedelta
from statistics import median


@dataclass(frozen=True)
class Bar:
    day: date
    open: float
    high: float
    low: float
    close: float

    @property
    def spread(self):
        return self.high - self.low

    @property
    def lower_wick(self):
        return min(self.open, self.close) - self.low


def week_of(day):
    return day - timedelta(days=day.weekday())


def near_low(bar, typical):
    return (
        bar.spread > 0
        and bar.close >= bar.low + 0.55 * bar.spread
        and bar.close - bar.low >= 0.20 * typical
    )


def support_levels(bars):
    pivots = [b.low for i, b in enumerate(bars[1:-1], start=1)
              if b.low <= bars[i - 1].low and b.low <= bars[i + 1].low]
    return pivots + [min(b.low for b in bars)]


def weekly_context(weeks):
    """Return support and rejection using only weeks through the current one."""
    if len(weeks) < 9:
        return None
    recent = weeks[-13:-1]
    typical = median(b.spread for b in recent)
    if typical <= 0:
        return None
    current, prior = weeks[-1], weeks[-2]
    levels = support_levels(recent)
    support = min(levels, key=lambda level: abs(level - current.low))
    if abs(current.low - support) <= 0.5 * typical and near_low(current, typical):
        if current.low < support < current.close:
            return "Sweep and reclaim", current, support
        if current.close >= support and current.lower_wick >= 0.20 * current.spread:
            return "HIVE style rejection", current, support

    # Recovery over two weeks is valid even without a textbook hammer.
    support = min(support_levels(recent[:-1]), key=lambda level: abs(level - prior.low))
    if (
        abs(prior.low - support) <= 0.5 * typical
        and current.low >= prior.low and current.close > current.open
        and current.close > max(support, (prior.high + prior.low) / 2)
        and current.close > prior.close
    ):
        return "HIVE style recovery", prior, support

    # Selloff, rebound and pause. The pause must still hold the rebound low.
    selloff, rebound, pause = weeks[-3:]
    reference = min(b.low for b in weeks[-12:-3])
    if (
        selloff.close < selloff.open and selloff.low <= reference + 0.5 * typical
        and rebound.close > rebound.open and rebound.low >= selloff.low
        and rebound.close >= selloff.close + 0.35 * typical
        and pause.low > selloff.low and pause.spread <= 0.85 * rebound.spread
        and pause.close < rebound.high and pause.high <= rebound.high
    ):
        return "Tempus AI rebound and pause", selloff, reference
    return None


def daily_pattern(bars, i, typical):
    a, b, c = bars[i - 2:i + 1]
    if (
        c.close > c.open and a.close < a.open and b.close < b.open
        and b.open < a.close and c.close > b.close
    ):
        gap = "full gap" if b.high < a.low else "open below prior close"
        return f"HIVE daily sequence ({gap})", i - 2
    if i >= 6:
        prior_low = min(x.low for x in bars[i - 5:i])
        if c.low < prior_low < c.close and near_low(c, typical):
            return "Daily sweep and reclaim", i
    if c.lower_wick >= 0.35 * c.spread and near_low(c, typical):
        return "Daily low rejection", i
    if (
        a.close > a.open and b.low > a.low and c.low >= b.low
        and c.spread < a.spread and c.close < a.high and c.close >= b.close
    ):
        return "Higher low and daily pause", i - 2
    return None


def daily_setup(bars, start, weekly_low=None):
    typical = median(b.spread for b in bars[-20:])
    for i in range(len(bars) - 1, max(5, start - 1, len(bars) - 11), -1):
        match = daily_pattern(bars, i, typical)
        if match is None:
            continue
        name, first = match
        if first < max(start, 1):
            continue
        if weekly_low is not None and name == "Daily low rejection" and bars[i].low > weekly_low + typical:
            continue
        trigger = max(b.high for b in bars[max(0, first - 1):i + 1])
        return {
            "daily_pattern": name, "daily_date": str(bars[i].day),
            "trigger": trigger, "daily_low": min(b.low for b in bars[first:i + 1]),
            "distance_pct": 100 * (trigger / bars[-1].close - 1),
            "crossed": any(b.high > trigger for b in bars[i + 1:]) or bars[-1].close >= trigger,
        }
    return None


def detect(bars, weeks):
    context = weekly_context(weeks)
    if context is None:
        return {"state": "no_weekly_rejection"}
    family, rejection, support = context
    result = {
        "state": "awaiting_daily", "weekly_pattern": family,
        "rejection_week_ending": str(rejection.day), "weekly_low": rejection.low,
        "support": support, "close": bars[-1].close,
    }
    start = next(i for i, b in enumerate(bars) if b.day >= week_of(rejection.day))
    if any(b.low < rejection.low for b in bars if b.day > rejection.day):
        return result | {"state": "invalidated"}

    daily = daily_setup(bars, start, rejection.low)
    if daily is None:
        return result
    state = "already_triggered" if daily.pop("crossed") else "watch"
    return result | daily | {
        "state": state, "weekly_risk_pct": 100 * (1 - rejection.low / bars[-1].close),
    }
