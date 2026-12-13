"""Bounded chronological replay of ASA and W detectors on dated OHLCV.
Not a portfolio backtest, not independent out-of-sample optimisation.
"""
import csv
import json
from collections import Counter
from pathlib import Path
from statistics import mean
from scanner import Candle
from accumulation_absorption import evaluate_asa
from bullish_w import evaluate_bwr
from lifecycle import classify, secondary_retest, ELIGIBLE

def load(path):
    with open(path,newline='',encoding='utf-8') as f:
        rows=list(csv.DictReader(f))
    bars=[Candle(r['date'],*(float(r[k]) for k in ('open','high','low','close'))) for r in rows]
    if not bars or any(a.day>=b.day for a,b in zip(bars,bars[1:])) or any(not 0<b.low<=min(b.open,b.close)<=max(b.open,b.close)<=b.high for b in bars):
        raise ValueError('Invalid dated OHLCV sample')
    return bars,{r['date']:float(r['volume']) for r in rows}

def evaluate_forward(item,future,*,cost_bps=10,slippage_bps=5,horizon=10):
    # Signal known at close; earliest executable fill is subsequent session.
    # For breakout use stop-entry simulation; if stop and entry are both
    # touched in a bar, conservatively record stop loss. No fill above zone.
    entry=item.get('entry_trigger')
    stop=item.get('invalidation')
    upper=item.get('entry_zone_high')
    lower=item.get('entry_zone_low')
    if not entry or not stop or not upper or not lower or not future:
        return None
    fill=None;exits=[];ambiguous=False
    for b in future[:horizon]:
        if fill is None:
            if item['actionable']:
                price=b.open
                if not lower<=price<=upper or price<=stop:
                    return None
            else:
                if b.low<=stop and b.high<entry:
                    return None
                if b.high<entry:
                    continue
                price=max(b.open,entry)
                if price>upper:
                    return None
                ambiguous=b.low<=stop
            fill=price*(1+slippage_bps/10000)
            if fill>upper:
                return None
        if b.low<=stop:
            exits.append((b,min(b.open,stop)))
            break
        exits.append((b,b.close))
    if fill is None or not exits:
        return None
    exit_price=exits[-1][1]*(1-slippage_bps/10000)
    # Intrabar favourable excursion on stop bar is not assumed available.
    favourable=[b.high for b,_ in exits if b.low>stop]
    adverse=[b.low for b,_ in exits]
    return dict(net_return_pct=100*(exit_price/fill-1)-2*cost_bps/100,
        mfe_pct=100*(max([fill]+favourable)/fill-1),
        mae_pct=100*(min([fill]+adverse)/fill-1),ambiguous_entry_stop=ambiguous)

def replay(bars,volumes):
    import exchange_calendars as calendars
    cal=calendars.get_calendar('XNYS',start=bars[0].day,end='2017-03-01')
    expected=[s.date().isoformat() for s in cal.sessions if bars[0].day<=s.date().isoformat()<=bars[-1].day]
    if [b.day for b in bars]!=expected:
        raise ValueError('Historical fixture has missing exchange sessions')
    from scanner import week
    counts=Counter()
    states=Counter()
    outcomes=[]
    legacy_outcomes=[]
    seen=set()
    legacy_seen=set()
    completed_week_ends={d for d in expected if week(cal.next_session(d).date().isoformat())!=week(d)}
    # Observe each completed daily close; weekly detector cutoff never includes
    # unfinished weekly candles. Future bars are used only for evaluation.
    for i in range(65,len(bars)-10):
        data=bars[:i+1]
        vol={b.day:volumes[b.day] for b in data}
        day=data[-1].day
        next_session=cal.next_session(day).date().isoformat()
        weekly_cutoff=max((d for d in expected[:i+1] if d in completed_week_ends),default=None)
        if not weekly_cutoff:
            continue
        weekly=[b for b in data if b.day<=weekly_cutoff]
        old=evaluate_asa(weekly,vol,{})['matches']+evaluate_bwr(weekly,vol,{},cal.next_session(weekly_cutoff).date().isoformat())['matches']
        current=evaluate_asa(data,vol,{},next_session=next_session,weekly_cutoff=weekly_cutoff)['matches']+evaluate_bwr(data,vol,{},next_session,weekly_cutoff=weekly_cutoff)['matches']
        counts['decision_dates']+=1
        counts['legacy_detected_observations']+=len(old)
        for x in current:
            counts['new_detected_observations']+=1
            r=classify(x,data,vol)
            if not r:
                continue
            states[r['state']]+=1
            if r['state'] in ELIGIBLE:
                counts['new_eligible_observations']+=1
            if r['state'] in ('entry missed','overextended','setup invalidated'):
                counts['new_expired_observations_excluded']+=1
            for op in (r,secondary_retest(r,data,vol)):
                if op and op['state'] in ELIGIBLE and op['opportunity_id'] not in seen:
                    seen.add(op['opportunity_id'])
                    counts['new_unique_eligible']+=1
                    out=evaluate_forward(op,bars[i+1:])
                    if out:
                        outcomes.append(out)
        # Apply the new lifecycle to exactly the legacy candidates too;
        # this is a like-for-like eligibility comparison, not a return comparison.
        for x in old:
            r=classify(x,data,vol)
            if r and r['state'] in ELIGIBLE:
                counts['legacy_candidates_still_eligible']+=1
            else:
                counts['legacy_candidates_excluded_by_lifecycle']+=1
            if r and r['opportunity_id'] and r['opportunity_id'] not in legacy_seen:
                legacy_seen.add(r['opportunity_id'])
                if x.get('trigger') is not None or x.get('state')=='confirmed reclaim':
                    trial=dict(r,actionable=x.get('state')=='confirmed reclaim')
                    out=evaluate_forward(trial,bars[i+1:])
                    if out:
                        legacy_outcomes.append(out)
    return dict(sample='AAPL 2015-02-17 to 2017-02-16',sessions=len(bars),
        counts=dict(counts),states=dict(states),forward_simulated_fills=len(outcomes),legacy_forward_simulated_fills=len(legacy_outcomes),
        legacy_mean_net_return_pct=round(mean(x['net_return_pct'] for x in legacy_outcomes),4) if legacy_outcomes else None,
        legacy_mean_mfe_pct=round(mean(x['mfe_pct'] for x in legacy_outcomes),4) if legacy_outcomes else None,
        legacy_mean_mae_pct=round(mean(x['mae_pct'] for x in legacy_outcomes),4) if legacy_outcomes else None,
        mean_net_return_pct=round(mean(x['net_return_pct'] for x in outcomes),4) if outcomes else None,
        mean_mfe_pct=round(mean(x['mfe_pct'] for x in outcomes),4) if outcomes else None,
        mean_mae_pct=round(mean(x['mae_pct'] for x in outcomes),4) if outcomes else None,
        cost_bps_per_side=10,slippage_bps_per_side=5,horizon_sessions=10,
        limitation='One known surviving stock, exploratory overlapping observations; not a portfolio or independent holdout study.')

if __name__=='__main__':
    path=Path(__file__).parent/'validation'/'aapl-2015-2017.csv'
    print('LIFECYCLE_REPLAY '+json.dumps(replay(*load(path)),sort_keys=True),flush=True)
