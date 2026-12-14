"""One listing, multiple independent setup families; no duplicate scan jobs."""
from collections import Counter
from copy import deepcopy
from lifecycle import ranking, ELIGIBLE


def setups_for(row, *, raw=False):
    """Never turn an old, invalidated or extended setup into a fresh entry."""
    if not raw and 'lifecycle_setups' in row:
        return sorted(row['lifecycle_setups'],key=ranking,reverse=True)
    choices={}
    def accept(item, source=None, context=None):
        x=deepcopy(item)
        family=x['family']
        close=x.get('latest_close',row.get('latest_close'))
        trigger=x.get('trigger')
        stop=x.get('invalidation')
        if close is None or stop is None or not 0<stop or (not raw and stop>=close):
            return
        risk=100*(1-stop/close)
        distance=100*(trigger/close-1) if trigger is not None else None
        x.update(risk_pct=risk,distance_to_trigger_pct=distance,
                 candle_source=source,context=context or {},latest_close=close)
        if not raw and trigger is not None and (distance is None or distance<0 or distance>6 or risk>12):
            x['evidence']=dict(x.get('evidence') or {},original_trigger=trigger,
                watchlist_reason='Outside fresh entry distance or risk limits')
            x.update(state='structure watchlist',trigger=None)
        elif not raw and trigger is not None:
            x['state']='pending breakout'
        # Retain independently identified families, prefer a pending valid setup.
        rank=lambda y:(y.get('trigger') is not None,y.get('score') or 0)
        key=(family,x.get('signal_week'),trigger,stop) if raw else family
        if key not in choices or rank(x)>rank(choices[key]):
            choices[key]=x

    for name in ('structure','demand','supply','amr','bwr','asa'):
        section=row.get(name) or {}
        for item in section.get('matches',[]):
            accept(item,section.get('candle_source'),section.get('context'))

    # Older detector evidence remains in the full export. It must not
    # generate a duplicate family or claim a fresh entry from an older week.
    if row.get('status')=='matched' and row.get('rejection_week')==row.get('completed_week'):
        if not {'consolidation retest','structure break retest'} & {x['family'] for x in choices.values()}:
            bar=row['weekly_ohlc']
            accept(dict(family='consolidation retest',state='pending breakout',
                score=None,signal_week=row['rejection_week'],origin_week=row.get('breakout_week'),
                support=row['support'],trigger=bar[2],invalidation=row['invalidation'],
                volume_ratio=row.get('volume_ratio'),signal_ohlcv=row.get('signal_ohlcv'),rejection='legacy strict rejection',
                evidence=dict(weekly_ohlc=bar,breakout_week=row.get('breakout_week'),
                    support_week=row.get('support_week'))),row.get('candle_source'))
    w=row.get('wide_base') or {}
    if w.get('status')=='matched' and 'wide accumulation' not in choices:
        accept(dict(family='wide accumulation',state=w['entry_state'],score=None,
            signal_week=row.get('completed_week'),origin_week=w.get('base_start'),
            support=w.get('support'),trigger=w.get('trigger'),invalidation=w.get('invalidation'),
            volume_ratio=w.get('volume_ratio'),signal_ohlcv=w.get('signal_ohlcv'),latest_close=w.get('latest_close'),
            evidence=dict(base_weeks=w.get('base_weeks'),segment_supports=w.get('segment_supports'),
                          shape='rounded')),w.get('candle_source'),w.get('context'))
    return sorted(choices.values(),key=lambda x:(x.get('trigger') is not None,x.get('score') or 0),reverse=True)


def live_listing(row):
    setups=setups_for(row)
    if not setups:
        return None
    return dict(symbol=row['symbol'],venue=row.get('venue'),code=row.get('code'),
                company=row.get('company'),currency=row.get('currency'),
                groups=row.get('groups',[]),latest_close=row.get('latest_close'),
                completed_week=row.get('completed_week'),market_cutoff=row.get('market_cutoff'),source_url=row.get('source_url'),setups=setups)


def final_report(report):
    rows=[dict(row, setups=setups_for(row)) for row in report['rows']]
    listings=[item for row in rows if (item:=live_listing(row)) is not None]
    lifecycle_mode=any('lifecycle_setups' in row for row in rows)
    if lifecycle_mode:
        listings.sort(key=lambda r:max(ranking(s) for s in r['setups']),reverse=True)
    else:
        listings.sort(key=lambda r:max((s.get('trigger') is not None,s.get('score') or 0) for s in r['setups']),reverse=True)
    qualified=sum(any(s.get('state') in ELIGIBLE for s in r['setups']) for r in listings) if lifecycle_mode else len(listings)
    weekly_mode=any(s.get('lifecycle_version')=='weekly-support-v2' for r in listings for s in r['setups'])
    shortlist=[dict(r,setups=[s for s in r['setups'] if s.get('weekly_support_validated') and s.get('eligible')]) for r in listings] if weekly_mode else listings
    if weekly_mode:
        shortlist=[r for r in shortlist if r['setups']]
    family_counts=Counter(s['family'] for r in shortlist for s in r['setups'])
    stage_counts=Counter(s['state'] for r in listings for s in r['setups'])
    return dict(report,rows=rows,qualified_listings=qualified, historical_or_developing_listings=len(listings)-qualified, family_counts=dict(family_counts),
                stage_counts=dict(stage_counts),unified_shortlist=shortlist[:20])
