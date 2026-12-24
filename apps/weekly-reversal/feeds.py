"""Read the current sheet and validate keyless or saved OHLC against exchange calendars."""
import csv
import io
import json
import math
import os
import re
from datetime import date, timedelta, datetime, timezone
from functools import lru_cache
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from scanner import Candle, week

FLOORS = {'USD': 5, 'CAD': 5, 'GBP': 1, 'GBX': 100, 'HKD': 5}
ALIASES = {'NYSE': 'NYSE', 'NYS': 'NYSE', 'NYQ': 'NYSE',
           'NASDAQ': 'NASDAQ', 'NMS': 'NASDAQ', 'NGM': 'NASDAQ', 'NCM': 'NASDAQ',
           'NYSEAMERICAN': 'NYSEAMERICAN', 'ASE': 'NYSEAMERICAN', 'AMEX': 'NYSEAMERICAN',
           'NYSEARCA': 'NYSEARCA', 'PCX': 'NYSEARCA', 'BATS': 'BATS', 'BTS': 'BATS',
           'LSE': 'LON', 'LON': 'LON', 'LSE AIM': 'AIM', 'AIM': 'AIM',
           'TSE': 'TSX', 'TOR': 'TSX', 'TSX': 'TSX', 'HKG': 'HKG', 'HKGEX': 'HKG',
           'OTC': 'OTC', 'OTCMKTS': 'OTC', 'PNK': 'OTC', 'OQB': 'OTC', 'OQX': 'OTC'}
CALENDARS = {'NYSE': 'XNYS', 'NASDAQ': 'XNAS', 'NYSEAMERICAN': 'XNYS',
             'NYSEARCA': 'XNYS', 'BATS': 'XNYS', 'LON': 'XLON', 'AIM': 'XLON',
             'TSX': 'XTSE', 'HKG': 'XHKG', 'OTC': 'XNYS'}


class FeedError(ValueError):
    def __init__(self, status, detail):
        super().__init__(detail)
        self.status = status


def request(url, headers=None):
    with urlopen(Request(url, headers={'User-Agent': 'WeeklyReversalWatchlist/1.0',
                                        **(headers or {})}), timeout=12) as response:
        return response.read().decode('utf-8')


def sheet_values():
    """Application Default Credentials stay on the server and use read-only scope."""
    import google.auth
    from google.auth.transport.requests import Request as AuthRequest
    sheet_id = os.environ.get('WEEKLY_SHEET_ID', '').strip()
    if not re.fullmatch(r'[A-Za-z0-9_-]+', sheet_id):
        raise ValueError('Set WEEKLY_SHEET_ID or upload a current Stock Groups CSV export.')
    credentials, _ = google.auth.default(scopes=['https://www.googleapis.com/auth/spreadsheets.readonly'])
    credentials.refresh(AuthRequest())
    a1 = quote("'Stock Groups'!A:Z", safe='')
    url = f'https://sheets.googleapis.com/v4/spreadsheets/{sheet_id}/values/{a1}'
    return json.loads(request(url, {'Authorization': 'Bearer ' + credentials.token}))['values']


def csv_values(content):
    return list(csv.reader(io.StringIO(content.lstrip('\ufeff'))))


def listing(exchange_value, symbol):
    explicit = [x.strip() for x in exchange_value.split(';') if ':' in x]
    if not explicit:
        return '', symbol
    venue, code = explicit[-1].split(':', 1)
    venue = venue.strip().upper()
    if 'LSE AIM' in exchange_value.upper() and venue == 'LON':
        venue = 'AIM'
    return ALIASES.get(venue, ''), code.strip().upper()


def universe(values):
    if not values:
        raise ValueError('The sheet has no rows.')
    headers = {str(value).strip().casefold(): i for i, value in enumerate(values[0])}
    required = ('stock name', 'ticker', 'group', 'instrument type', 'exchange / currency')
    if not all(key in headers for key in required):
        raise ValueError('Upload the Stock Groups tab with its original headers.')
    output = {}
    for cells in values[1:]:
        def get(key):
            i = headers.get(key, len(cells))
            return str(cells[i] or '').strip() if i < len(cells) else ''

        symbol = get('ticker').upper()
        if not symbol:
            continue
        name, group, instrument, exchange = (get(key) for key in required if key != 'ticker')
        venue, code = listing(exchange, symbol)
        key = (venue, code) if venue else ('', symbol, name.casefold())
        groups = [part.strip() for part in group.split(';') if part.strip()]
        if key not in output:
            output[key] = dict(symbol=symbol, company=name, groups=[], instrument=instrument,
                               exchange=exchange, venue=venue, code=code)
        output[key]['groups'] = list(dict.fromkeys(output[key]['groups'] + groups))
    return list(output.values())


def saved_values(content):
    reader = csv.DictReader(io.StringIO(content.lstrip('\ufeff')))
    required = {'ticker', 'exchange', 'currency', 'date', 'open', 'high', 'low', 'close'}
    if not required.issubset(reader.fieldnames or []):
        raise ValueError('OHLC CSV requires ticker,exchange,currency,date,open,high,low,close.')
    saved = {}
    for row in reader:
        venue = ALIASES.get(row['exchange'].strip().upper())
        if not venue:
            continue
        key = (venue, row['ticker'].strip().upper())
        currency = normalize_currency(row['currency'])
        feed_currency, candles = saved.setdefault(key, (currency, []))
        if currency != feed_currency:
            raise ValueError(f'Conflicting currencies in saved candles for {key[1]}.')
        candles.append([row[k] for k in ('date', 'open', 'high', 'low', 'close')])
    return saved


def normalize_currency(value):
    value = str(value or '').strip()
    return 'GBX' if value in {'GBp', 'GBX', 'GBx'} else value.upper()


def yahoo(venue, code, cutoff, *, volume=False, history_days=366, start_day=None):
    suffix = {'LON': '.L', 'AIM': '.L', 'TSX': '.TO', 'HKG': '.HK'}.get(venue, '')
    symbol = code.replace('.', '-') + suffix
    from datetime import datetime, timezone
    last = datetime.combine(date.fromisoformat(cutoff) + timedelta(days=2), datetime.min.time(),
                            tzinfo=timezone.utc)
    start = (datetime.combine(date.fromisoformat(start_day), datetime.min.time(), tzinfo=timezone.utc)
             if start_day else last - timedelta(days=history_days))
    query = urlencode(dict(period1=int(start.timestamp()),
                           period2=int(last.timestamp()), interval='1d'))
    url = f'https://query1.finance.yahoo.com/v8/finance/chart/{quote(symbol, safe="")}?{query}'
    result = json.loads(request(url))['chart']['result'][0]
    meta = result['meta']
    actual = ALIASES.get(str(meta['exchangeName']).upper())
    valid = actual == venue or (venue == 'AIM' and actual == 'LON')
    if not valid or str(meta['symbol']).upper() != symbol:
        raise FeedError('unresolved listing', f'Yahoo returned {meta.get("exchangeName")} {meta.get("symbol")}')
    times = [datetime.fromtimestamp(x, ZoneInfo(meta['exchangeTimezoneName'])).date().isoformat()
             for x in result['timestamp']]
    prices = result['indicators']['quote'][0]
    fields = ('open', 'high', 'low', 'close', 'volume') if volume else ('open', 'high', 'low', 'close')
    if any(len(prices[key]) != len(times) for key in fields):
        raise FeedError('insufficient data', 'Yahoo timestamp and OHLCV array lengths differ')
    bars = zip(times, *(prices[key] for key in fields))
    return 'Yahoo Finance', normalize_currency(meta['currency']), list(bars), url


def _etf_history_columns(page, keys):
    """Read Stock Analysis column arrays using the unadjusted close and full precision."""
    decoder = json.JSONDecoder()
    for match in re.finditer(r'\bcols:\s*(\[[^\[\]]{1,220}\])\s*,\s*v:\s*(?=\[\[)', page):
        try:
            names = json.loads(match[1])
            if not all(isinstance(n, str) for n in names) or not set(keys) <= set(names):
                continue
            columns, _ = decoder.raw_decode(page, match.end())
        except json.JSONDecodeError:
            continue
        if len(set(names)) != len(names) or len(columns) != len(names):
            raise FeedError('insufficient data', 'Ambiguous ETF history fields')
        fields = dict(zip(names, columns))
        if not all(isinstance(fields[k], list) for k in keys) or len({len(fields[k]) for k in keys}) != 1:
            raise FeedError('insufficient data', 'ETF history column lengths differ')
        if any(not isinstance(day, str) or not re.fullmatch(r'20\d\d-\d\d-\d\d', day)
               for day in fields['t']):
            raise FeedError('insufficient data', 'Invalid ETF history dates')
        return list(zip(*(fields[k] for k in keys)))
    return []


def stock_analysis(venue, code, *, volume=False, instrument='stock'):
    foreign = {'LON': 'lon', 'AIM': 'aim', 'TSX': 'tsx', 'HKG': 'hkg', 'OTC': 'otc'}
    slug = quote(code.lower(), safe='')
    path = f'quote/{foreign[venue]}/{slug}' if venue in foreign else f'{"etf" if instrument.casefold() == "etf" else "stocks"}/{slug.replace(".", "-")}'
    url = f'https://stockanalysis.com/{path}/history/?p=1'
    page = request(url)
    title = re.search(r'<title>([^<]+)', page)
    if venue in foreign and not (title and re.search(
            rf'\b{foreign[venue]}:{re.escape(code)}\b', title[1], re.I)):
        raise FeedError('unresolved listing', 'Stock Analysis page did not confirm the exchange and ticker')
    if venue not in foreign:
        label = re.search(r'\b(NASDAQ|NYSE\s?AMERICAN|NYSE\s?ARCA|NYSE|BATS|CBOE):\s*'
                          r'([A-Z0-9.\-]+)\s*·', page, re.I)
        if (not label or ALIASES.get(label[1].upper().replace(' ', ''), 'BATS' if label[1].upper() == 'CBOE' else '') != venue
                or label[2].upper().replace('-', '.') != code.replace('-', '.')):
            raise FeedError('unresolved listing', 'Stock Analysis page did not confirm the exchange and ticker')
    currency_field = re.search(r'\bcurr:\{[^{}]*?\bprice:"(USD|CAD|GBX|GBp|GBP|HKD)"', page)
    if not currency_field:
        currency_field = re.search(r'·\s*(?:Currency is |Price in )?(USD|CAD|GBX|GBp|GBP|HKD)\b', page)
    if not currency_field:
        currency_field = re.search(r'\b(?:currency|currencyCode):"(USD|CAD|GBX|GBp|GBP|HKD)"', page)
    if not currency_field:
        raise FeedError('unresolved currency', 'Stock Analysis currency was missing')
    bars = []
    keys = 'tohlcv' if volume else 'tohlc'
    for row in re.findall(r'\{[^{}]*t:"20\d\d-\d\d-\d\d"[^{}]*\}', page):
        fields = dict(re.findall(r'\b([tohlcv]):("[^"]+"|-?[\d.]+)', row))
        if all(key in fields for key in 'tohlc'):
            bars.append([fields.get(key, '').strip('"') for key in keys])
    if not bars and instrument.casefold() == 'etf':
        bars = _etf_history_columns(page, keys)
    return 'Stock Analysis', normalize_currency(currency_field[1]), bars, url


def exchange_sessions(venue, as_of, *, history_days=390, completed_daily=False):
    import exchange_calendars as calendars
    supplied = date.fromisoformat(as_of)
    start = supplied - timedelta(days=history_days)
    end = supplied + timedelta(days=6)
    calendar = calendars.get_calendar(CALENDARS[venue], start=start.isoformat(), end=end.isoformat())
    grouped = {}
    for session in calendar.sessions:
        day = session.date().isoformat()
        grouped.setdefault(week(day), []).append(day)
    now = datetime.now(timezone.utc)
    ends = {days[-1] for days in grouped.values() if days[-1] < as_of or
            (days[-1] == as_of and calendar.session_close(days[-1]).to_pydatetime() <= now)}
    if not ends:
        raise ValueError('No completed exchange week before the requested date.')
    cutoff = max(ends)
    if completed_daily:
        completed = [day for part in grouped.values() for day in part if day < as_of or (day == as_of and calendar.session_close(day).to_pydatetime() <= now)]
        if completed:
            cutoff = max(completed)
    days = [day for part in grouped.values() for day in part if day <= cutoff]
    return cutoff, ends, days


def next_exchange_session(venue, cutoff):
    import exchange_calendars as calendars
    calendar = calendars.get_calendar(CALENDARS[venue])
    return calendar.next_session(cutoff).date().isoformat()


def verified_bars(raw, cutoff, expected, ends):
    bars = {}
    expected_set = set(expected)
    for day, *numbers in raw:
        if day not in expected_set:
            continue
        try:
            bar = Candle(day, *(float(x) for x in numbers))
        except (TypeError, ValueError):
            continue
        if not (all(math.isfinite(x) and x > 0 for x in bar[1:])
                and bar.low <= min(bar.open, bar.close) <= max(bar.open, bar.close) <= bar.high):
            continue
        if day in bars and bars[day] != bar:
            raise FeedError('insufficient data', f'Conflicting candles on {day}')
        bars[day] = bar
    if not bars:
        raise FeedError('missing data', 'No valid OHLC candles')
    if cutoff not in bars:
        raise FeedError('stale data', f'Latest candle {max(bars)}. Expected {cutoff}.')
    first = min(bars)
    previous = [day for day in expected if day < first]
    if previous and previous[-1] not in ends:
        first = next((day for day in expected if day > first and week(day) != week(first)), cutoff)
    missing = [day for day in expected if day >= first and day not in bars]
    if missing:
        raise FeedError('insufficient data', f'Missing {len(missing)} exchange session(s), first {missing[0]}')
    clean = [bars[day] for day in expected if day >= first]
    if len({week(bar.day) for bar in clean}) < 12:
        raise FeedError('insufficient data', 'Fewer than 12 complete exchange weeks')
    return clean
