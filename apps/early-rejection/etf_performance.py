"""US ETF price returns. One dated window per request, independent of stock signals."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from math import isfinite
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Window:
    session: str
    previous: str
    week_base: str
    intraday: bool = False


def window_for(sessions, intraday=False):
    """Use the actual last exchange session before this Monday, even over holidays."""
    current = date.fromisoformat(sessions[-1])
    monday = (current - timedelta(days=current.weekday())).isoformat()
    base = next((s for s in reversed(sessions) if s < monday), None)
    if not base:
        raise ValueError('Previous week close missing from calendar')
    return Window(sessions[-1], sessions[-2], base, intraday)


def us_window(now=None):
    """The US listings share NYSE core trading hours. Never cache a clock decision."""
    import exchange_calendars as calendars

    now = now or datetime.now(timezone.utc)
    day = now.astimezone(ZoneInfo('America/New_York')).date()
    cal = calendars.get_calendar('XNYS', start=day - timedelta(days=28), end=day)
    sessions = [s.date().isoformat() for s in cal.sessions]
    intraday = False
    if sessions[-1] == day.isoformat():
        if now < cal.session_open(sessions[-1]).to_pydatetime():
            sessions.pop()
        else:
            intraday = now < cal.session_close(sessions[-1]).to_pydatetime()
    return window_for(sessions, intraday)


def returns(bars, window):
    """Require all three exact dates from one listing and provider. No forward fills."""
    required = {window.session, window.previous, window.week_base}
    closes = {}
    for bar in bars:
        day = bar[0]
        if day not in required:
            continue
        try:
            close = float(bar[4])
        except (TypeError, ValueError) as exc:
            raise ValueError('Missing close on ' + day) from exc
        if not isfinite(close) or close <= 0:
            raise ValueError('Invalid close on ' + day)
        if day in closes and closes[day] != close:
            raise ValueError('Conflicting quotes on ' + day)
        closes[day] = close
    if required - closes.keys():
        raise ValueError('Missing quote for ' + ', '.join(sorted(required - closes.keys())))
    last = closes[window.session]
    return dict(latest_close=last, market_cutoff=window.session,
                weekly_session=window.session, weekly_base_session=window.week_base,
                daily_base_session=window.previous, intraday=window.intraday,
                daily_change_pct=100 * (last / closes[window.previous] - 1),
                weekly_change_pct=100 * (last / closes[window.week_base] - 1))
