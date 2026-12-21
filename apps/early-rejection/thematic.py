"""Explicit research themes; never modify the archived stock screening rules."""
import json
from pathlib import Path
from functools import lru_cache

@lru_cache(maxsize=1)
def catalogue():
    return json.loads(Path(__file__).with_name('thematic_watchlist.json').read_text(encoding='utf-8'))

def expand(base):
    watch={x['ticker']:x['themes'] for x in catalogue()['watch_stocks']}
    rows=[dict(r, themes=watch[r['symbol']]) if r['symbol'] in watch else r for r in base]
    if not set(watch).issubset({r['symbol'] for r in base}):
        raise ValueError('A thematic watch stock is missing from the archived universe')
    keys={(r['venue'],r['code']) for r in rows}
    for e in catalogue()['etfs']:
        key=e['venue'],e['ticker']
        if key in keys:
            raise ValueError('Duplicate thematic ETF listing: '+e['ticker'])
        keys.add(key)
        rows.append(dict(symbol=e['ticker'],company=e['name'],groups=[],themes=[e['theme']],
                         instrument='ETF',exchange=':'.join(key),venue=key[0],code=key[1]))
    return rows

def reports(rows, listings):
    scanned={(r.get('venue'),r.get('code')):r for r in rows}
    etfs, stocks=[],[]
    for r in listings:
        if not r.get('themes'):
            continue
        hit=scanned.get((r['venue'],r['code']),{})
        item={k:r[k] for k in ('symbol','company','venue','code','themes','instrument')}
        item.update({k:hit.get(k) for k in ('daily_change_pct','weekly_change_pct','market_cutoff','weekly_session','provider','source_url','reason')})
        item['status']=hit.get('status','not scanned')
        (etfs if r['instrument']=='ETF' else stocks).append(item)
    return dict(etfs=etfs,stocks=stocks)
