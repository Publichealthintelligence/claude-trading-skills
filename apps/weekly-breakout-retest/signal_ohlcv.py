"""OHLCV evidence from the exact verified candles used by the detector."""
from collections import defaultdict
from math import isfinite
from scanner import aggregate, week
from wide_base import completed_periods, period_key


class SignalCandles:
    def __init__(self, daily, volumes, next_session=None, weekly_cutoff=None):
        self.volumes = volumes
        self.periods = {
            'daily': {b.day: b for b in daily},
            'weekly': {b.day: b for b in aggregate([x for x in daily if not weekly_cutoff or x.day<=weekly_cutoff])},
        }
        if next_session:
            for name, months in (('monthly', 1), ('quarterly', 3)):
                self.periods[name] = {b.day: b for b in completed_periods(daily, months, next_session)}
        self.groups = defaultdict(list)
        for b in daily:
            self.groups['daily', b.day].append(b)
            self.groups['weekly', week(b.day)].append(b)
            self.groups['monthly', period_key(b.day, 1)].append(b)
            self.groups['quarterly', period_key(b.day, 3)].append(b)

    def get(self, day, timeframe='weekly'):
        b = self.periods.get(timeframe, {}).get(day)
        if b is None:
            return None
        key = day if timeframe == 'daily' else week(day) if timeframe == 'weekly' else period_key(day, 1 if timeframe == 'monthly' else 3)
        sessions = self.groups[timeframe, key]
        values = [self.volumes.get(x.day) for x in sessions]
        valid = [v for v in values if isinstance(v, (int, float)) and isfinite(v) and v >= 0]
        total = sum(valid) if len(valid) == len(sessions) else None
        if total is not None and not isfinite(total):
            total = None
        width = b.high - b.low
        return dict(timeframe=timeframe, date=b.day, open=b.open, high=b.high,
                    low=b.low, close=b.close, volume=total,
                    volume_sessions=len(valid), expected_sessions=len(sessions),
                    volume_status='complete' if total is not None else 'unverified',
                    lower_wick_pct=100*(min(b.open,b.close)-b.low)/width if width else None,
                    closing_position_pct=100*(b.close-b.low)/width if width else None)

    def attach(self, section):
        for item in section.get('matches', []):
            timeframe = (item.get('evidence') or {}).get('timeframe', 'weekly')
            item['signal_ohlcv'] = self.get(item.get('signal_week'), timeframe)
        return section
