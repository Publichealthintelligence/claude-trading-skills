"""Explicit research themes; never modify the archived stock screening rules."""
import json
from pathlib import Path
from functools import lru_cache

@lru_cache(maxsize=1)
def catalogue():
    return json.loads(Path(__file__).with_name('thematic_watchlist.json').read_text(encoding='utf-8'))

def active_rows(rows):
    """Owner exclusions apply to active scans and restored results, never archived files."""
    excluded=set(catalogue()['excluded_symbols'])
    return [r for r in rows if str(r.get('symbol','')).upper() not in excluded]

def scan_order(rows):
    """Make ETF market context available early in a manual scan, without changing rankings."""
    return sorted(rows, key=lambda r: r.get('instrument','').casefold()!='etf')

def expand(base):
    base=active_rows(base)
    watch={x['ticker']:x['themes'] for x in catalogue()['watch_stocks']}
    rows=[dict(r, themes=watch[r['symbol']]) if r['symbol'] in watch else r for r in base]
    if not set(watch).issubset({r['symbol'] for r in base}):
        raise ValueError('A thematic watch stock is missing from the archived universe')
    keys={(r['venue'],r['code']) for r in rows}
    funds = catalogue()['traditional_etfs'] + catalogue()['etfs']
    if len({e['ticker'] for e in funds}) != len(funds):
        raise ValueError('Duplicate ETF ticker')
    for e in funds:
        key=e['venue'],e['ticker']
        if key in keys:
            raise ValueError('Duplicate thematic ETF listing: '+e['ticker'])
        keys.add(key)
        rows.append(dict(symbol=e['ticker'],company=e['name'],groups=[],themes=[e['theme']],
                         instrument='ETF',exchange=':'.join(key),venue=key[0],code=key[1],
                         etf_category=e.get('category','thematic')))
    return rows

def reports(rows, listings):
    scanned={(r.get('venue'),r.get('code')):r for r in rows}
    etfs, stocks, sectors, markets=[],[],[],[]
    for r in listings:
        if not r.get('themes'):
            continue
        hit=scanned.get((r['venue'],r['code']),{})
        item={k:r[k] for k in ('symbol','company','venue','code','themes','instrument')}
        item.update({k:hit.get(k) for k in ('daily_change_pct','weekly_change_pct','market_cutoff','weekly_session','weekly_base_session','daily_base_session','intraday','provider','source_url','reason')})
        item['status']=hit.get('status','not scanned')
        if r['instrument'] == 'ETF' and not item.get('weekly_base_session'):
            # Restored legacy reports compare two finished weeks, not week to date.
            item.update(weekly_change_pct=None, weekly_session=None)
        if hit.get('attempts') and item['status']=='unavailable':
            item['reason']='; '.join(a['provider']+': '+a['reason'] for a in hit['attempts'])
        if r['instrument']!='ETF': stocks.append(item)
        elif r.get('etf_category')=='sector': sectors.append(item)
        elif r.get('etf_category')=='market': markets.append(item)
        else: etfs.append(item)
    for group in (etfs, sectors, markets):
        group.sort(key=lambda i: (i['weekly_change_pct'] is None,
                                  -round(i['weekly_change_pct'] or 0, 2), i['symbol']))
    return dict(etfs=etfs,stocks=stocks,sector_etfs=sectors,market_etfs=markets)
