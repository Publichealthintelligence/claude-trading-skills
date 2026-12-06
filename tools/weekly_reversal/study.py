"""Historical alert outcomes at the next session or later."""

from statistics import mean

from patterns import daily_setup, detect, week_of


TRIGGER_SESSIONS = 5
HOLD_SESSIONS = 10
ROUND_TRIP_COST = 0.002
TARGET_R = 2


def trade_outcome(future, trigger, stop):
    if stop >= trigger:
        return None
    for i, bar in enumerate(future[:TRIGGER_SESSIONS]):
        # An opening gap through invalidation cancels the pending order.
        if bar.open <= stop:
            return None
        if bar.high <= trigger:
            if bar.low <= stop:
                return None
            continue
        entry = max(trigger, bar.open)
        target = entry + TARGET_R * (entry - stop)
        for j, session in enumerate(future[i:i + HOLD_SESSIONS]):
            if j and session.open <= stop:
                return 100 * (session.open / entry - 1 - ROUND_TRIP_COST)
            if j and session.open >= target:
                return 100 * (session.open / entry - 1 - ROUND_TRIP_COST)
            # Daily OHLC cannot establish order. Charge the stop first.
            if session.low <= stop:
                return 100 * (stop / entry - 1 - ROUND_TRIP_COST)
            if session.high >= target:
                return 100 * (target / entry - 1 - ROUND_TRIP_COST)
        return 100 * (future[i + HOLD_SESSIONS - 1].close / entry - 1 - ROUND_TRIP_COST)
    return None


def historical(bars, weeks, floor, family):
    index = {b.day: i for i, b in enumerate(bars)}
    returns, baseline = [], []
    signals = 0
    # Use the same ticker and horizon. This is a descriptive comparison,
    # with the baseline limited to daily setups during a weekly pullback.
    for i in range(8, len(weeks) - 1):
        week = weeks[i]
        end = index[week.day]
        if len(bars) - end - 1 < TRIGGER_SESSIONS + HOLD_SESSIONS - 1 or week.close < floor:
            continue
        start = index[next(b.day for b in bars[max(0, end - 5):end + 1] if b.day >= week_of(week.day))]
        past = bars[max(0, end - 99):end + 1]
        future = bars[end + 1:end + 1 + TRIGGER_SESSIONS + HOLD_SESSIONS - 1]
        signal = detect(past, weeks[max(0, i - 12):i + 1])
        if signal["state"] == "watch" and signal["weekly_pattern"] == family:
            signals += 1
            net = trade_outcome(future, signal["trigger"], signal["weekly_low"])
            if net is not None:
                returns.append(net)
        elif signal["state"] == "no_weekly_rejection" and week.low < weeks[i - 1].low:
            match = daily_setup(past, len(past) - (end - start + 1))
            if match and not match["crossed"]:
                net = trade_outcome(future, match["trigger"], week.low)
                if net is not None:
                    baseline.append(net)

    return {
        "signals": signals, "triggered": len(returns),
        "mean_net_pct": round(mean(returns), 2) if returns else None,
        "win_rate_pct": round(100 * sum(r > 0 for r in returns) / len(returns), 1) if returns else None,
        "baseline_triggered": len(baseline),
        "baseline_mean_net_pct": round(mean(baseline), 2) if baseline else None,
        "evidence": "Limited evidence" if min(len(returns), len(baseline)) < 20 else "Historical simulation",
    }
