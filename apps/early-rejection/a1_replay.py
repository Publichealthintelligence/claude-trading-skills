"""Causal historical coverage replay; not a profitability backtest."""
import csv,json
from pathlib import Path
from collections import Counter
from data import calendar,following
from a1 import scan,aggregate
def replay():
    path=Path(__file__).resolve().parent.parent/'weekly-breakout-retest'/'validation'/'aapl-2015-2017.csv'
    with path.open() as f: rows=sorted((r['date'],*(float(r[k]) for k in ('open','high','low','close','volume'))) for r in csv.DictReader(f))
    _,_,sessions=calendar('NASDAQ',rows[-1][0]); nxt=dict(zip(sessions,sessions[1:]))
    counts=Counter()
    for i in range(1,len(rows)+1):
        prefix=rows[:i]
        groups=aggregate(prefix,'weekly',[d for d in sessions if d<=prefix[-1][0]],lambda d:nxt.get(d) or following('NASDAQ',d))
        counts[scan(groups)['status']]+=1
    return {'sessions':len(rows),'statuses':dict(counts),'not_profitability_validation':True}
if __name__=='__main__': print(json.dumps(replay(),indent=2))
