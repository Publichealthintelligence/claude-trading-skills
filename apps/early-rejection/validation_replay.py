"""Chronological signal replay on the existing public example, not a profitability backtest."""
import csv, json
from collections import Counter
from pathlib import Path
from engine import scan, plain
def replay():
    path=Path(__file__).resolve().parent.parent/'weekly-breakout-retest'/'validation'/'aapl-2015-2017.csv'
    with path.open() as f:
        rows=[(r['date'],*(float(r[k]) for k in ('open','high','low','close','volume'))) for r in csv.DictReader(f)]
    rows.sort(key=lambda r:r[0])
    sections={}
    for name,start,end in [('development',20,len(rows)//2),('validation',len(rows)//2,3*len(rows)//4),('test',3*len(rows)//4,len(rows)+1)]:
        c=Counter(); anchors=set()
        for i in range(start,end):
            r=scan(plain(rows[:i]),'daily',rows[:i])
            c[r['status']]+=1
            if r['status']=='research_candidate': anchors.add(r['confirmation_date'])
        sections[name]={'observations':sum(c.values()),'statuses':dict(c),'distinct_candidate_confirmation_dates':sorted(anchors)}
    return {'dataset':'AAPL public historical example, single survivor','sessions':len(rows),'first':rows[0][0],'last':rows[-1][0],'sections':sections,'not_profitability_validation':True}
if __name__=='__main__': print(json.dumps(replay(),indent=2))
