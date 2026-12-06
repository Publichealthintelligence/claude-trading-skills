"""Run the diary scanner from a Google Sheet or a local CSV and OHLC file."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
import json
import math
from pathlib import Path
import re
import sys
from threading import Event
from urllib.parse import quote

from patterns import Bar, detect, week_of


EXCHANGES = {
    "NMS": "XNYS", "NGM": "XNYS", "NCM": "XNYS", "NYQ": "XNYS",
    "ASE": "XNYS", "PCX": "XNYS", "BTS": "XNYS", "NAS": "XNYS",
    "TOR": "XTSE", "LSE": "XLON", "ASX": "XASX",
}
PREFIXES = {
    "NASDAQ": "XNYS", "NYSE": "XNYS", "AMEX": "XNYS", "NYSEARCA": "XNYS",
    "TSX": "XTSE", "LSE": "XLON", "ASX": "XASX",
}
SUFFIXES = {"XNYS": "", "XTSE": ".TO", "XLON": ".L", "XASX": ".AX"}


def read_sheet(sheet_id, credentials_file):
    from google.auth import default, load_credentials_from_file
    from google.auth.transport.requests import AuthorizedSession

    scopes = ["https://www.googleapis.com/auth/spreadsheets.readonly"]
    credentials, _ = (
        load_credentials_from_file(credentials_file, scopes=scopes)
        if credentials_file else default(scopes=scopes)
    )
    range_name = quote("'Stock Groups'!A:C", safe="")
    url = f"https://sheets.googleapis.com/v4/spreadsheets/{quote(sheet_id, safe='')}/values/{range_name}"
    with AuthorizedSession(credentials) as session:
        response = session.get(url, timeout=30)
        response.raise_for_status()
        return response.json()["values"]


def universe(rows):
    if not rows or [v.strip().lower() for v in rows[0][:3]] != ["stock name", "ticker", "group"]:
        raise ValueError("Expected the headers Stock Name, Ticker, Group in columns A to C.")
    entries = {}
    for row in rows[1:]:
        if len(row) < 2 or not row[1].strip():
            continue
        ticker = row[1].strip().upper()
        entry = entries.setdefault(ticker, {"names": set(), "groups": set()})
        if row[0].strip():
            entry["names"].add(row[0].strip())
        if len(row) >= 3:
            entry["groups"].update(group.strip() for group in row[2].split(";") if group.strip())
    return entries


def provider_symbol(ticker):
    prefix, separator, symbol = ticker.partition(":")
    if not separator:
        symbol = prefix
        calendar = next((key for key, suffix in SUFFIXES.items() if suffix and symbol.endswith(suffix)), None)
    else:
        calendar = PREFIXES.get(prefix)
        if calendar is None:
            raise ValueError("unsupported exchange prefix")
        suffix = SUFFIXES[calendar]
        if suffix and not symbol.endswith(suffix):
            symbol += suffix
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,19}", symbol):
        raise ValueError("unsupported ticker spelling; supply a Yahoo exchange-qualified symbol")
    if calendar is None and re.fullmatch(r"[A-Z]{1,5}\.[A-Z]", symbol):
        symbol = symbol.replace(".", "-")
    return symbol, calendar


@lru_cache
def exchange_calendar(name):
    import exchange_calendars as xcals
    return xcals.get_calendar(name)


@lru_cache
def cutoff(calendar_name, now):
    calendar = exchange_calendar(calendar_name)
    day = now.astimezone(calendar.tz).date()
    monday = week_of(day)
    sessions = calendar.sessions_in_range(str(monday - timedelta(days=10)), str(monday + timedelta(days=6)))
    complete = [s for s in sessions if calendar.session_close(s).to_pydatetime() + timedelta(minutes=30) <= now]
    last_week_session = sessions[-1]
    if last_week_session not in complete:
        complete = [s for s in complete if s.date() < monday]
    return complete[-1].date()


def convert_bars(rows):
    bars = {}
    for row in rows:
        bar = Bar(date.fromisoformat(row["date"]), *(float(row[f]) for f in ("open", "high", "low", "close")))
        values = (bar.open, bar.high, bar.low, bar.close)
        if all(math.isfinite(v) and v > 0 for v in values) and bar.low <= min(bar.open, bar.close) <= max(bar.open, bar.close) <= bar.high:
            bars[bar.day] = bar
    return [bars[d] for d in sorted(bars)]


def weekly_bars(bars, calendar_name):
    grouped = defaultdict(list)
    for bar in bars:
        grouped[week_of(bar.day)].append(bar)
    calendar = exchange_calendar(calendar_name)
    weekly = []
    for monday, group in grouped.items():
        expected = calendar.sessions_in_range(str(monday), str(monday + timedelta(days=6)))
        if [bar.day for bar in group] != [session.date() for session in expected]:
            # Do not bridge a missing market week with a misleading candle.
            weekly.clear()
            continue
        weekly.append(Bar(group[-1].day, group[0].open, max(b.high for b in group),
                          min(b.low for b in group), group[-1].close))
    return weekly


def yahoo_data(symbol, years):
    import yfinance as yf

    ticker = yf.Ticker(symbol)
    frame = ticker.history(period=f"{years}y", interval="1d", auto_adjust=False, actions=False)
    if frame.empty:
        raise ValueError("Yahoo returned no daily candles")
    metadata = ticker.history_metadata
    return {
        "calendar": EXCHANGES.get(metadata.get("exchangeName")),
        "currency": metadata.get("currency"), "exchange": metadata.get("fullExchangeName"),
        "instrument_type": metadata.get("instrumentType"),
        "bars": [
            {"date": day.date().isoformat(), **{f.lower(): float(row[f]) for f in ("Open", "High", "Low", "Close")}}
            for day, row in frame.iterrows()
        ],
    }


def markdown(payload):
    counts = payload["counts"]
    lines = ["# Weekly bullish rejection watchlist", "",
             f"Source: {payload['source']}. Scan as of {payload['as_of']}.", "",
             f"Requested: {payload['requested']} | Evaluated: {payload['evaluated']} | Qualifying: {counts.get('watch', 0)}",
             f"Coverage: {payload['coverage']}.",
             f"Completed weeks ending: {', '.join(payload['completed_weeks']) or 'Unavailable'}",
             f"Minimum prices by currency: {payload['floors']}.",
             f"Other outcomes: {', '.join(f'{k} {v}' for k, v in counts.items() if k != 'watch') or 'None'}", ""]
    for heading, results in (("Watchlist", payload["watchlist"]), ("Awaiting daily evidence", payload["awaiting_daily"])):
        lines += [f"## {heading}", ""]
        if not results:
            lines += ["None.", ""]
        for row in results:
            name = re.sub(r"[\r\n]+", " ", ", ".join(row["groups"]))
            symbol = row["symbol"]
            lines += [f"### {row['ticker']} ({row['exchange']})",
                      f"Groups: {name or 'Unspecified'}.",
                      f"Weekly: {row['weekly_pattern']}, week ending {row['rejection_week_ending']}. "
                      f"Support {row['support']:.2f}; invalidation low {row['weekly_low']:.2f} {row['currency']}."]
            if row["state"] == "watch":
                lines += [f"Daily: {row['daily_pattern']} on {row['daily_date']}.",
                          f"Close {row['close']:.2f}; trigger {row['trigger']:.2f} "
                          f"({row['distance_pct']:.2f}% away); daily low {row['daily_low']:.2f}; "
                          f"weekly low {row['weekly_risk_pct']:.2f}% below close."]
                evidence = row.get("history")
                if evidence:
                    lines += [f"Historical signals {evidence['signals']}; triggered {evidence['triggered']}; "
                              f"mean net return {evidence['mean_net_pct']}; win rate {evidence['win_rate_pct']}; "
                              f"comparison mean net return {evidence['baseline_mean_net_pct']} "
                              f"({evidence['baseline_triggered']} triggered). {evidence['evidence']}."]
            lines += [f"[Chart](https://finance.yahoo.com/quote/{quote(symbol, safe='')}/chart/)", ""]
    if payload["issues"]:
        lines += ["## Data gaps", ""]
        lines += [f"* {issue['ticker']}: {issue['reason']}" for issue in payload["issues"]]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--sheet-id")
    source.add_argument("--universe-csv")
    parser.add_argument("--google-credentials")
    parser.add_argument("--ohlc-json", help="Offline data keyed by Yahoo symbols")
    parser.add_argument("--as-of", help="ISO date for replay, interpreted as end of day UTC")
    parser.add_argument("--limit", type=int, help="Explicitly limit a diagnostic scan")
    parser.add_argument("--offset", type=int, default=0, help="Skip this many sorted tickers before scanning")
    parser.add_argument("--workers", type=int, choices=range(1, 9), default=4)
    parser.add_argument("--min-usd", type=float, default=5)
    parser.add_argument("--output", default="weekly-reversal-report")
    args = parser.parse_args()
    if (args.limit is not None and args.limit < 1) or args.offset < 0 or not math.isfinite(args.min_usd) or args.min_usd < 0:
        parser.error("limit must be positive; offset and min-usd must be nonnegative")
    output = Path(args.output)
    report_paths = [Path(str(output) + suffix) for suffix in (".json", ".md")]
    input_paths = [Path(p).resolve() for p in (args.universe_csv, args.ohlc_json, args.google_credentials) if p]
    if any(path.resolve() in input_paths for path in report_paths):
        parser.error("output report would overwrite an input file")
    if args.universe_csv:
        with open(args.universe_csv, encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.reader(stream))
    else:
        rows = read_sheet(args.sheet_id, args.google_credentials)
    entries = universe(rows)
    offline = json.loads(Path(args.ohlc_json).read_text(encoding="utf-8")) if args.ohlc_json else None
    now = (datetime.fromisoformat(args.as_of).replace(hour=23, minute=59, tzinfo=timezone.utc)
           if args.as_of else datetime.now(timezone.utc))
    counts = Counter()
    results = []
    issues = []
    floors = {"USD": args.min_usd, "CAD": 5.0, "GBP": 5.0, "GBp": 500.0, "GBX": 500.0, "AUD": 5.0}
    completed = set()
    tickers = sorted(entries)
    selected = tickers[args.offset:][:args.limit]
    rate_limited = Event()

    def scan_ticker(ticker):
        try:
            symbol, expected_calendar = provider_symbol(ticker)
            if rate_limited.is_set():
                return None, None, {"ticker": ticker, "reason": "Not attempted after Yahoo rate limit"}
            data = offline[symbol] if offline is not None else yahoo_data(symbol, 5)
            calendar_name = data.get("calendar")
            if calendar_name not in SUFFIXES or (expected_calendar and expected_calendar != calendar_name):
                raise ValueError("unverified or mismatched exchange calendar")
            if expected_calendar is None and calendar_name != "XNYS":
                raise ValueError("non-US listing needs an explicit exchange prefix or Yahoo suffix")
            if data.get("instrument_type") not in (None, "EQUITY", "ETF"):
                raise ValueError("unsupported instrument type")
            floor = floors.get(data.get("currency"))
            if floor is None:
                raise ValueError("unsupported or missing quote currency")
            end = cutoff(calendar_name, now)
            bars = [b for b in convert_bars(data["bars"]) if b.day <= end]
            weeks = weekly_bars(bars, calendar_name) if bars else []
            if len(weeks) < 9 or weeks[-1].day != end:
                raise ValueError(f"stale or insufficient completed candles; expected {end}")
            result = {"state": "below_price_floor"} if bars[-1].close < floor else detect(bars, weeks)
            result |= {"ticker": ticker, "symbol": symbol, "exchange": data.get("exchange") or calendar_name,
                       "groups": sorted(entries[ticker]["groups"]), "currency": data["currency"]}
            if result["state"] == "watch":
                from study import historical
                result["history"] = historical(bars, weeks, floor, result["weekly_pattern"])
            return result, str(end), None
        except Exception as error:
            reason = str(error).splitlines()[0][:220] or type(error).__name__
            if offline is None and ("rate limit" in reason.lower() or "too many requests" in reason.lower()):
                rate_limited.set()
            return None, None, {"ticker": ticker, "reason": reason}

    # Initialize calendars before worker threads use the shared cache.
    for name in SUFFIXES:
        exchange_calendar(name)
    with ThreadPoolExecutor(max_workers=args.workers) as workers:
        for index, (result, end, issue) in enumerate(workers.map(scan_ticker, selected), start=1):
            if issue:
                issues.append(issue)
            else:
                completed.add(end)
                counts[result["state"]] += 1
                results.append(result)
            if index % 100 == 0:
                print(f"Processed {index}/{len(selected)} tickers.", flush=True)
    watch = sorted((r for r in results if r["state"] == "watch"), key=lambda r: (r["distance_pct"], r["ticker"]))
    if len(selected) < len(tickers):
        counts["outside_diagnostic_slice"] = len(tickers) - len(selected)
    if not results:
        coverage = "No tickers evaluated"
    elif len(results) == len(tickers):
        coverage = "Complete"
    else:
        coverage = "Partial"
    if rate_limited.is_set():
        coverage += " (Yahoo rate limit halted requests)"
    payload = {
        "source": "Saved OHLC JSON" if offline is not None else "Yahoo Finance via yfinance",
        "as_of": now.isoformat(), "requested": len(tickers), "evaluated": len(results),
        "coverage": coverage, "floors": floors,
        "completed_weeks": sorted(completed), "counts": dict(counts), "watchlist": watch[:10],
        "awaiting_daily": [r for r in results if r["state"] == "awaiting_daily"],
        "decisions": results, "issues": issues,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    report_paths[0].write_text(json.dumps(payload, indent=2, allow_nan=False), encoding="utf-8")
    report_paths[1].write_text(markdown(payload), encoding="utf-8")
    print(f"Evaluated {len(results)}/{len(tickers)}; {len(watch)} matches; {len(issues)} data gaps.")
    return 3 if rate_limited.is_set() else (0 if results else 2)


if __name__ == "__main__":
    sys.exit(main())
