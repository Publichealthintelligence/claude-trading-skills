"""Standalone weekly breakout retest scanner."""
import argparse
import json
import math
import sys
import threading
import webbrowser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from datetime import date, timedelta
from functools import lru_cache
from http import HTTPStatus
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError

HERE = Path(__file__).resolve().parent
SHARED = HERE.with_name('weekly-reversal')
sys.path.insert(0, str(SHARED))

from app import Dashboard, FUND_GROUPS, csv_report, today
import feeds
from market_store import coverage
from retest import PARAMETERS, Rules, evaluate, parse_rules
from wide_base import evaluate_wide_base
from structure import evaluate_structure, relative_volume, period_context
from wide_base import completed_periods
from scanner import aggregate
from demand_reversal import evaluate_demand
from supply_patterns import evaluate_supply
from macro_amr import evaluate_amr
from bullish_w import evaluate_bwr
from signal_ohlcv import SignalCandles
from lifecycle import classify, ranking
from weekly_support import detect as detect_weekly_support, archive_legacy
from unified import setups_for
from accumulation_absorption import evaluate_asa

TEMPLATE = SHARED / 'stock_groups_template.csv'


class ScanCancelled(Exception):
    """Cooperative cancellation of a unified scan."""


def scan(as_of, *, symbols=(), workers=8, rules=Rules(), price_floors=None, include_wide_base=True, include_structure=True, include_demand=False, unified_mode=False, market_store=None, progress=lambda done, total: None, on_result=lambda row: None, cancel_event=None):
    price_floors = feeds.FLOORS if price_floors is None else price_floors
    values = feeds.csv_values(TEMPLATE.read_text(encoding='utf-8-sig'))
    universe = feeds.universe(values)
    if symbols:
        universe = [row for row in universe if row['symbol'] in symbols]
        missing = set(symbols) - {row['symbol'] for row in universe}
        if missing:
            raise ValueError('Ticker missing from embedded stock list: ' + ', '.join(sorted(missing)))
    limited = threading.Event()

    @lru_cache(maxsize=32)
    def calendar_context(venue):
        cutoff, ends, sessions = feeds.exchange_sessions(venue, as_of)
        if not (include_wide_base or include_structure or include_demand):
            return cutoff, ends, sessions, [], set(), None
        try:
            _, long_ends, long_sessions = feeds.exchange_sessions(venue, as_of, history_days=1500)
            next_session = feeds.next_exchange_session(venue, cutoff)
        except (KeyError, ValueError):
            # An unavailable extended calendar must not disable the legacy scan.
            return cutoff, ends, sessions, [], set(), None
        return cutoff, ends, sessions, long_sessions, long_ends, next_session

    @lru_cache(maxsize=32)
    def daily_context(venue):
        return feeds.exchange_sessions(venue, as_of, history_days=3000, completed_daily=True)

    def check_cancel():
        if cancel_event is not None and cancel_event.is_set():
            raise ScanCancelled()

    def lookup(row):
        check_cancel()
        if (row['instrument'].casefold() not in {'stock', 'adr'}
                or FUND_GROUPS.intersection(group.casefold() for group in row['groups'])):
            return dict(row, status='excluded instrument')
        venue, ticker = row['venue'], row['code']
        if not venue or not ticker:
            return dict(row, status='unresolved listing')
        try:
            cutoff, ends, sessions, long_sessions, long_ends, next_session = calendar_context(venue)
        except (KeyError, ValueError) as error:
            return dict(row, status='unresolved calendar', reason=str(error))
        try:
            market_cutoff, daily_ends, daily_sessions = daily_context(venue) if unified_mode else (cutoff,ends,sessions)
            daily_next = feeds.next_exchange_session(venue,market_cutoff) if unified_mode else next_session
        except (KeyError,ValueError) as error:
            return dict(row,status='unresolved calendar',reason=str(error))
        row = dict(row, completed_week=cutoff, market_cutoff=market_cutoff)
        attempts = []
        statuses = []
        provisional = None
        wide_evidence = None
        structure_evidence = None
        demand_evidence = None
        supply_evidence = None
        history_days = 2922 if unified_mode else 1461 if (include_wide_base or include_structure or include_demand) and long_sessions else 366
        providers = (
            [('Yahoo Finance', lambda: feeds.yahoo(venue, ticker, market_cutoff, volume=True, history_days=history_days)),
             ('Stock Analysis', lambda: feeds.stock_analysis(venue, ticker, volume=True))]
            if market_store is None else
            [(p, lambda provider=p: market_store.get(provider, venue, ticker, market_cutoff,
                                                      volume=True, history_days=history_days, completed_daily=True) if unified_mode else market_store.get(provider, venue, ticker, cutoff, volume=True, history_days=history_days))
             for p in ('Yahoo Finance', 'Stock Analysis')])
        for provider, load in providers:
            check_cancel()
            if market_store is None and provider == 'Yahoo Finance' and limited.is_set():
                attempts.append('Yahoo Finance skipped after rate limit')
                continue
            try:
                source, currency, records, url, *access = load()
                check_cancel()
                legacy_start = (date.fromisoformat(cutoff) - timedelta(days=364)).isoformat()
                bars = feeds.verified_bars([item[:5] for item in records if item[0] >= legacy_start], cutoff, sessions, ends)
                current_bars = feeds.verified_bars([item[:5] for item in records],market_cutoff,daily_sessions,daily_ends) if unified_mode else bars
                floor = price_floors[currency]
            except feeds.FeedError as error:
                attempts.append(f'{provider}: {error}')
                statuses.append(error.status)
                continue
            except (OSError, KeyError, ValueError, TypeError, IndexError) as error:
                if provider == 'Yahoo Finance' and isinstance(error, HTTPError) and error.code == 429:
                    limited.set()
                attempts.append(f'{provider}: {error}')
                continue
            volumes = {}
            for day, *_, volume in records:
                try:
                    value = float(volume)
                    if math.isfinite(value) and value >= 0:
                        volumes[day] = value
                except (ValueError, TypeError):
                    continue
            result = (evaluate(bars, volumes, rules) if current_bars[-1].close >= floor
                      else {'status': 'below price floor'})
            if unified_mode:
                recent_evidence = SignalCandles(bars, volumes)
                result['latest_week_ohlcv'] = recent_evidence.get(bars[-1].day)
                result['signal_ohlcv'] = recent_evidence.get(result.get('rejection_week'))
            if (include_wide_base or include_structure or include_demand) and current_bars[-1].close >= floor:
                try:
                    if not long_sessions or not next_session:
                        raise feeds.FeedError('unresolved extended calendar', 'Wide base period completion unavailable')
                    long_bars = feeds.verified_bars([item[:5] for item in records], cutoff, long_sessions, long_ends)
                except feeds.FeedError as error:
                    long_bars = None
                    history_error = dict(status=error.status, reason=str(error))
                evidence_index = SignalCandles(long_bars if long_bars is not None else bars, volumes, next_session) if unified_mode else None
                if include_wide_base:
                    wide = evaluate_wide_base(long_bars, volumes, next_session) if long_bars is not None else dict(history_error)
                    wide.update(candle_source=source, source_url=url)
                    if evidence_index and wide.get('status') == 'matched':
                        wide['signal_ohlcv'] = evidence_index.get(bars[-1].day)
                    if wide_evidence is None or (wide_evidence['status'] != 'matched' and wide['status'] == 'matched'):
                        wide_evidence = wide
                    result['wide_base'] = wide_evidence
                if include_structure:
                    # Short verified history may support shorter patterns, but never
                    # pretend incomplete monthly or quarterly history is bullish.
                    structural = evaluate_structure(long_bars if long_bars is not None else bars, volumes, next_session)
                    structural.update(candle_source=source, source_url=url,
                                      history_scope='extended' if long_bars is not None else 'recent only')
                    if evidence_index:
                        evidence_index.attach(structural)
                    if structure_evidence is None or (structure_evidence['status'] != 'matched' and structural['status'] == 'matched'):
                        structure_evidence = structural
                    result['structure'] = structure_evidence
                if include_demand:
                    data = long_bars if long_bars is not None else bars
                    weeks = aggregate(data)
                    context = dict(weekly=period_context(weeks,13,4),
                        monthly=period_context(completed_periods(data,1,next_session),6,2),
                        quarterly=period_context(completed_periods(data,3,next_session),3,2))
                    if not next_session:
                        for period in ('monthly','quarterly'):
                            context[period]['confirmed'] = False
                    demand = evaluate_demand(data, context, relative_volume(data,volumes,weeks))
                    demand.update(context=context,candle_source=source,source_url=url)
                    if evidence_index:
                        evidence_index.attach(demand)
                    if demand_evidence is None or (demand_evidence['status'] != 'matched' and demand['status']=='matched'):
                        demand_evidence = demand
                    result['demand'] = demand_evidence
                    supply = evaluate_supply(data,volumes,context)
                    supply.update(context=context,candle_source=source,source_url=url)
                    if evidence_index:
                        evidence_index.attach(supply)
                    if supply_evidence is None or (supply_evidence['status']!='matched' and supply['status']=='matched'):
                        supply_evidence = supply
                    result['supply'] = supply_evidence
                    if unified_mode:
                        amr = evaluate_amr(data, volumes, context)
                        amr.update(context=context,candle_source=source,source_url=url)
                        if evidence_index:
                            evidence_index.attach(amr)
                        result['amr'] = amr
                        bwr = evaluate_bwr(current_bars, volumes, context, daily_next, weekly_cutoff=cutoff)
                        bwr.update(context=context,candle_source=source,source_url=url)
                        if evidence_index:
                            current_evidence=SignalCandles(current_bars,volumes,daily_next,weekly_cutoff=cutoff)
                            current_evidence.attach(bwr)
                        result['bwr'] = bwr
                        asa = evaluate_asa(current_bars, volumes, context, next_session=daily_next, weekly_cutoff=cutoff)
                        asa.update(context=context,candle_source=source,source_url=url)
                        if evidence_index:
                            current_evidence.attach(asa)
                        result['asa'] = asa
            if not unified_mode and result['status'] == 'volume unverified' and provider == 'Yahoo Finance':
                attempts.append('Yahoo Finance: usable OHLC but incomplete confirmation volume')
                provisional = dict(row, **result, attempts=attempts, candle_source=source,
                                   source_url=url, currency=currency, latest_close=bars[-1].close, last_candle=bars[-1].day,
                                   data_access=access[0] if access else 'direct feed')
                continue
            final=dict(row, **result, attempts=attempts, candle_source=source, source_url=url,
                        currency=currency, latest_close=current_bars[-1].close, last_candle=current_bars[-1].day,
                        data_access=access[0] if access else 'direct feed')
            if unified_mode:
                candidates=setups_for(final,raw=True)
                classified=[x for item in candidates if (x:=classify(item,current_bars,volumes,as_of=market_cutoff)) is not None]
                # The hosted scanner requires an independent weekly retest.
                # Legacy families remain visible as historical evidence, never current entries.
                classified=archive_legacy(classified)
                if current_bars[-1].close >= floor:
                    classified.extend(detect_weekly_support(current_bars,volumes,cutoff,market_cutoff,
                        source=source,context=(result.get('demand') or {}).get('context')))
                unique={}
                for item in sorted(classified,key=ranking,reverse=True):
                    key=item.get('opportunity_id') or (item['family'],item.get('signal_week'))
                    unique.setdefault(key,item)
                final['lifecycle_setups']=list(unique.values())
            return final
        if provisional is not None:
            return provisional
        return dict(row, status=statuses[-1] if statuses else 'missing data', attempts=attempts)

    def safe_lookup(row):
        try:
            return lookup(row)
        except ScanCancelled:
            raise
        except Exception:
            import logging
            logging.exception('Listing evaluation failed: %s:%s', row.get('venue'), row.get('code'))
            return dict(row, status='evaluation error', reason='Unexpected listing evaluation failure')

    rows = [None] * len(universe)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = {pool.submit(safe_lookup, listing): i for i, listing in enumerate(universe)}
        try:
            for done, future in enumerate(as_completed(pending), 1):
                check_cancel()
                row = future.result()
                rows[pending[future]] = row
                on_result(row)
                progress(done, len(universe))
        finally:
            if cancel_event is not None and cancel_event.is_set():
                for future in pending:
                    future.cancel()
    check_cancel()
    if market_store is not None:
        retry = [i for i, r in enumerate(rows) if r['status'] in
                 {'rate limited', 'missing data', 'stale data', 'insufficient data'}]
        if retry:
            market_store.wait_for_recovery()
        check_cancel()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            pending = {pool.submit(safe_lookup, universe[i]): i for i in retry}
            try:
                for future in as_completed(pending):
                    check_cancel()
                    i = pending[future]
                    row = future.result()
                    row['attempts'] = rows[i].get('attempts', []) + ['Recovery pass'] + row.get('attempts', [])
                    rows[i] = row
                    on_result(row)
            finally:
                if cancel_event is not None and cancel_event.is_set():
                    for future in pending:
                        future.cancel()
    check_cancel()
    matches = sorted((r for r in rows if r['status'] == 'matched'),
                     key=lambda r: (r['rejection_week'], r['volume_ratio'], r['wick_pct']), reverse=True)
    for rank, row in enumerate(matches, 1):
        row['rank'] = rank
    counts = Counter(r['status'] for r in rows)
    wide_rows = [dict(symbol=r['symbol'], company=r['company'], groups=r['groups'], currency=r['currency'], **r['wide_base'])
                 for r in rows if r.get('wide_base', {}).get('status') == 'matched']
    states = {'bullish retest': 2, 'breakout confirmed': 1, 'structure watchlist': 0}
    wide_rows.sort(key=lambda r: (states[r['entry_state']], r['score'], r['symbol']), reverse=True)
    wide_counts = Counter(r['wide_base']['status'] for r in rows if 'wide_base' in r)
    for rank, row in enumerate(wide_rows, 1):
        row['rank'] = rank
    structure_rows = [dict(symbol=r['symbol'], venue=r['venue'], currency=r['currency'],
                           company=r['company'], **setup)
                      for r in rows for setup in (r.get('structure',{}).get('matches',[])+r.get('demand',{}).get('matches',[])+r.get('supply',{}).get('matches',[]))]
    structure_rows.sort(key=lambda s:(s['trigger'] is not None,s['score'],s['symbol'],s['family']),reverse=True)
    structure_counts = Counter(s['family'] for s in structure_rows)
    structure_status = Counter(r.get('structure',{}).get('status','not evaluated') for r in rows)
    groups = Counter(group for row in matches for group in row['groups'])
    return dict(as_of=as_of, input_listings=len(universe), counts=dict(counts), data_coverage=coverage(rows, wide=include_wide_base),
                shortlist=matches[:10], wide_base_shortlist=wide_rows[:10], wide_base_counts=dict(wide_counts), include_wide_base=include_wide_base, include_structure=include_structure,
                structure_shortlist=structure_rows[:20], structure_counts=dict(structure_counts),
                structure_status=dict(structure_status), include_demand=include_demand,
                demand_counts=dict(Counter(r.get('demand',{}).get('status','not evaluated') for r in rows)), groups=dict(groups.most_common()), rows=rows, rules=asdict(rules), price_floors=price_floors)


class RetestDashboard(Dashboard):
    state = {'running': False}

    def do_GET(self):
        if self.path == '/' and self.local_host():
            self.respond(HERE.joinpath('dashboard.html').read_text(encoding='utf-8'), 'text/html')
        elif self.path == '/parameters' and self.local_host():
            defaults = asdict(Rules())
            options = {key: dict(label=label, min=lo, max=hi, unit=unit,
                                 default=100 * defaults[key] if unit == '%' else defaults[key])
                       for key, (label, lo, hi, unit) in PARAMETERS.items()}
            self.respond(json.dumps(options))
        else:
            super().do_GET()

    @classmethod
    def scan(cls, data, as_of):
        def progress(done, total):
            with cls.lock:
                cls.state.update(done=done, total=total)
        try:
            report = scan(as_of, rules=parse_rules(data.get('settings', {}), require_gap=data.get('require_gap') is True), progress=progress)
        except Exception as error:
            with cls.lock:
                cls.state.update(running=False, error=str(error))
        else:
            with cls.lock:
                cls.state.update(running=False, report=report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cli', action='store_true')
    parser.add_argument('--as-of', type=date.fromisoformat)
    parser.add_argument('--symbols', nargs='+', default=[])
    parser.add_argument('--workers', type=int, choices=range(1, 17), default=8)
    parser.add_argument('--require-gap', action='store_true')
    parser.add_argument('--output', type=Path, default=Path('breakout_retest_report.json'))
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--open-browser', action='store_true')
    args = parser.parse_args()
    cutoff = args.as_of.isoformat() if args.as_of else today()
    if cutoff > today():
        parser.error('The scan date cannot be in the future.')
    if args.cli:
        def progress(done, total):
            if done % 100 == 0 or done == total:
                print(f'{done}/{total}', flush=True)
        report = scan(cutoff, symbols=[x.upper() for x in args.symbols], workers=args.workers,
                      rules=Rules(require_gap=args.require_gap), progress=progress)
        args.output.write_text(json.dumps(report, indent=2), encoding='utf-8')
        args.output.with_suffix('.csv').write_text(csv_report(report), encoding='utf-8-sig')
        print(json.dumps(report['counts']))
    else:
        url = f'http://127.0.0.1:{args.port}'
        print(url, flush=True)
        with ThreadingHTTPServer(('127.0.0.1', args.port), RetestDashboard) as server:
            if args.open_browser:
                threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
            server.serve_forever()


if __name__ == '__main__':
    main()
