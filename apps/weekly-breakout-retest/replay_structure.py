"""Replay dated structural examples with verified pre-signal candles and separate outcomes.

CLI: python replay_structure.py cases.json candles.csv report.json
Cases require asset_id (or independent sample ID), venue, code, signal_week,
and optional expected_families / forbidden_families. CSV columns are
exchange,ticker,currency,date,open,high,low,close,volume. No future prices
are supplied to the detector. Prices must use one consistent adjustment basis.
"""
import argparse
import csv
import json
import math
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.with_name('weekly-reversal')))
import feeds
from scanner import Candle, aggregate
from structure import evaluate_structure, FAMILIES as STRUCTURAL_FAMILIES, period_context, relative_volume
from wide_base import completed_periods, evaluate_wide_base
from retest import evaluate
from demand_reversal import evaluate_demand, FAMILY
from supply_patterns import evaluate_supply, SPRING, CONTRACTION
from unified import setups_for

FAMILIES = (*STRUCTURAL_FAMILIES, FAMILY, SPRING, CONTRACTION)


def outcomes(setup, future, entry_sessions=5, holding_sessions=10, cost_pct=.20):
    """Hypothetical buy-stop at trigger, target 2R, conservative same-day ordering."""
    trigger,stop=setup['trigger'],setup['invalidation']
    if trigger is None:
        return dict(status='watchlist only')
    if len(future)<entry_sessions+holding_sessions:
        return dict(status='insufficient future sessions')
    entry=None
    for i,b in enumerate(future[:entry_sessions]):
        if b.open<=stop or (b.high<=trigger and b.low<=stop):
            return dict(status='invalidated before entry')
        if b.high>trigger:
            if b.open<=trigger and b.low<=stop:
                return dict(status='ambiguous entry and stop')
            entry=max(trigger,b.open)
            start=i
            break
    if entry is None:
        return dict(status='not triggered')
    target=entry+2*(entry-stop)
    for i,b in enumerate(future[start:start+holding_sessions]):
        if b.open<=stop:
            exit_price,reason=b.open,'stop gap'
        elif i>0 and b.open>=target:
            exit_price,reason=b.open,'target gap'
        elif b.low<=stop:
            exit_price,reason=stop,'stop'
        elif b.high>=target:
            exit_price,reason=target,'target'
        else:
            continue
        return dict(status='closed',entry_date=future[start].day,entry=entry,
                    exit_date=b.day,exit=exit_price,reason=reason,
                    net_pct=100*(exit_price/entry-1)-cost_pct)
    last=future[start+holding_sessions-1]
    return dict(status='closed',entry_date=future[start].day,entry=entry,
                exit_date=last.day,exit=last.close,reason='time exit',
                net_pct=100*(last.close/entry-1)-cost_pct)


def future_bars(raw, venue, cutoff):
    import exchange_calendars as calendars
    end=(date.fromisoformat(cutoff)+timedelta(days=45)).isoformat()
    cal=calendars.get_calendar(feeds.CALENDARS[venue],start=cutoff,end=end)
    expected=[d.date().isoformat() for d in cal.sessions if d.date().isoformat()>cutoff][:15]
    found={}
    for day,*numbers in raw:
        if day not in expected:
            continue
        try:
            b=Candle(day,*map(float,numbers[:4]))
        except (ValueError,TypeError):
            continue
        if not all(math.isfinite(x) and x>0 for x in b[1:]) or not b.low<=min(b.open,b.close)<=max(b.open,b.close)<=b.high:
            continue
        if day in found and found[day]!=b:
            return []
        found[day]=b
    return [found[d] for d in expected] if len(expected)==15 and all(d in found for d in expected) else []


def replay_case(case,raw):
    venue,cutoff=case['venue'],case['signal_week']
    actual,ends,sessions=feeds.exchange_sessions(venue,cutoff,history_days=1500)
    if actual!=cutoff:
        raise ValueError('signal_week must be the exact completed exchange week end')
    # Split at the signal before any aggregation, pivots, EMA or volume calculations.
    available=[r for r in raw if r[0]<=cutoff]
    bars=feeds.verified_bars([r[:5] for r in available],cutoff,sessions,ends)
    volume={}
    for day,*_,v in available:
        try:
            n=float(v)
            if math.isfinite(n) and n>=0:
                volume[day]=n
        except (TypeError,ValueError):
            pass
    next_session=feeds.next_exchange_session(venue,cutoff)
    weekly=aggregate(bars)
    context=dict(weekly=period_context(weekly,13,4),
                 monthly=period_context(completed_periods(bars,1,next_session),6,2),
                 quarterly=period_context(completed_periods(bars,3,next_session),3,2))
    structural=evaluate_structure(bars,volume,next_session)
    demand=evaluate_demand(bars,context,relative_volume(bars,volume,weekly))
    supply=evaluate_supply(bars,volume,context)
    wide=evaluate_wide_base(bars,volume,next_session)
    legacy=evaluate([b for b in bars if b.day >= (date.fromisoformat(cutoff)-timedelta(days=364)).isoformat()],volume)
    row=dict(legacy,completed_week=cutoff,latest_close=bars[-1].close,
             structure=structural,demand=dict(demand,context=context),
             supply=dict(supply,context=context),wide_base=wide)
    setups=setups_for(row)
    result=dict(status='matched' if setups else 'no qualifying setup',
                matches=setups,context=context,detectors=dict(structure=structural,
                demand=demand,supply=supply,wide_base=wide,legacy=legacy))
    detected={x['family'] for x in result['matches']}
    expected=set(case.get('expected_families',[]))
    forbidden=set(case.get('forbidden_families',[]))
    if (expected|forbidden)-set(FAMILIES) or expected&forbidden:
        raise ValueError('Invalid expected or forbidden family')
    # The following data is used only after the immutable signal result exists.
    future=future_bars(raw,venue,cutoff)
    return dict(case=case,result=result,expected_found=sorted(expected&detected),
                expected_missing=sorted(expected-detected),forbidden_detected=sorted(forbidden&detected),
                recognition_pass=(expected<=detected and not forbidden&detected) if expected or forbidden else None,
                outcomes=[dict(family=x['family'],**outcomes(x,future)) for x in result['matches']])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cases',type=Path)
    parser.add_argument('candles',type=Path)
    parser.add_argument('report',type=Path)
    args=parser.parse_args()
    cases=json.loads(args.cases.read_text(encoding='utf-8'))
    rows=defaultdict(list)
    currencies=defaultdict(set)
    with args.candles.open(encoding='utf-8-sig',newline='') as f:
        for item in csv.DictReader(f):
            key=(feeds.ALIASES.get(item['exchange'].upper()),item['ticker'].upper())
            rows[key].append([item[k] for k in ('date','open','high','low','close','volume')])
            currencies[key].add(feeds.normalize_currency(item['currency']))
    reports=[]
    for case in cases:
        key=(case['venue'],case['code'].upper())
        try:
            if len(currencies[key])!=1:
                raise ValueError('Missing or conflicting source currency')
            reports.append(replay_case(case,rows[key]))
        except (ValueError,KeyError,IndexError,TypeError) as exc:
            reports.append(dict(case=case,status='unverified data',reason=str(exc)))
    by_family={}
    for family in FAMILIES:
        outcomes_for_family=[o for r in reports for o in r.get('outcomes',[]) if o['family']==family]
        closed=[o['net_pct'] for o in outcomes_for_family if o['status']=='closed']
        by_family[family]=dict(total_signals=len(outcomes_for_family),closed=len(closed),
                              profitable_pct=100*sum(x>0 for x in closed)/len(closed) if closed else None,
                              mean_net_pct=sum(closed)/len(closed) if closed else None)
    args.report.write_text(json.dumps(dict(cases=reports,by_family=by_family),indent=2),encoding='utf-8')


if __name__=='__main__':
    main()
