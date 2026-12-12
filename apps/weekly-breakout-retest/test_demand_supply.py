import sys
import unittest
from datetime import date,timedelta
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.with_name('weekly-reversal')))
from scanner import Candle
from demand_reversal import evaluate_demand
from supply_patterns import evaluate_supply, SPRING, CONTRACTION
from unified import setups_for, live_listing, final_report

START=date(2025,1,6)


def base():
    rows=[]
    for w in range(26):
        for d,(o,h,l,c) in enumerate([(103,106,102,105),(105,110,104,108),
                                       (108,109,104,106),(106,107,100,102),(102,105,101,104)]):
            rows.append(Candle((START+timedelta(weeks=w,days=d)).isoformat(),o,h,l,c))
    return rows


def final_week(values):
    return base()+[Candle((START+timedelta(weeks=26,days=d)).isoformat(),*v)
                   for d,v in enumerate(values)]


def demand_fixture():
    return final_week([(105,106,102,103),(103,104,99,100),(100,105,99.5,104.5),
                       (104,104.8,102,103.8),(104,104.9,103,104)])


def spring_fixture():
    bars=final_week([(102,104,98.5,103),(103,107,102,106),(106,107,103,104),
                     (104,105,102,103),(100.5,102.4,100,102)])
    volume={b.day:100 for b in bars}
    volume[bars[-5].day]=120
    volume[bars[-1].day]=50
    return bars,volume


def contraction_fixture():
    rows=[];volume={}
    for w in range(40):
        if w<27:
            p=60+w*1.4;o,h,l,c,v=p+1,p+4,p,p+3,120
        elif w<31:o,h,l,c,v=98,110,92,102,120
        elif w<35:o,h,l,c,v=101,108,98,104,90
        elif w<39:o,h,l,c,v=103,108,102,106,60
        else:o,h,l,c,v=104,108,102.5,107,50
        for d in range(5):
            b=Candle((START+timedelta(weeks=w,days=d)).isoformat(),o,h,l,c)
            rows.append(b);volume[b.day]=v
    return rows,volume


class DemandSupplyTests(unittest.TestCase):
    def test_recovery_without_three_candle_hive_sequence(self):
        r=evaluate_demand(demand_fixture(),volume_ratio=1.1)
        self.assertEqual(r['status'],'matched')
        x=r['matches'][0]
        self.assertEqual(x['trigger'],105)
        self.assertEqual(x['invalidation'],99)
        self.assertEqual(x['state'],'pending breakout')
        self.assertEqual(x['rejection'],'bullish demand recovery')
        self.assertLess(x['risk_pct'],5)

    def test_breakdown_not_a_reversal(self):
        bars=demand_fixture()
        bars[-1]=bars[-1]._replace(open=104,high=104.9,low=87,close=88)
        self.assertFalse(evaluate_demand(bars)['matches'])

    def test_crossed_trigger_is_never_pending(self):
        bars=demand_fixture()
        bars[-1]=bars[-1]._replace(high=105.5,close=105.3)
        x=evaluate_demand(bars)['matches'][0]
        self.assertIsNone(x['trigger'])
        self.assertEqual(x['state'],'confirmed breakout nearby')
        self.assertEqual(x['confirmation_high'],105)

    def test_earlier_candidate_not_masked_by_newer_week(self):
        bars=demand_fixture()
        # New week stays above support, but no fresh weekly rejection.
        start=date.fromisoformat(bars[-1].day)+timedelta(days=3)
        bars += [Candle((start+timedelta(days=i)).isoformat(),104,104.8,103,104.3) for i in range(5)]
        x=evaluate_demand(bars)['matches'][0]
        self.assertEqual(x['trigger'],105)
        self.assertEqual(x['signal_week'],'2025-07-11')

    def test_spring_requires_lower_supply(self):
        bars,vol=spring_fixture()
        x=next(x for x in evaluate_supply(bars,vol,{})['matches'] if x['family']==SPRING)
        self.assertEqual(x['trigger'],102.4)
        self.assertEqual(x['invalidation'],98.5)
        for replacement in (None,150):
            vol[bars[-1].day]=replacement
            self.assertNotIn(SPRING,[x['family'] for x in evaluate_supply(bars,vol,{})['matches']])

    def test_contraction_requires_real_volume_contraction(self):
        bars,vol=contraction_fixture()
        x=next(x for x in evaluate_supply(bars,vol,{})['matches'] if x['family']==CONTRACTION)
        self.assertEqual(x['trigger'],108)
        self.assertEqual(x['invalidation'],102)
        self.assertEqual(x['evidence']['median_session_volume'],[120,90,60])
        self.assertNotIn(CONTRACTION,[x['family'] for x in evaluate_supply(bars,{b.day:100 for b in bars},{})['matches']])
        self.assertNotIn(CONTRACTION,[x['family'] for x in evaluate_supply(bars,{}, {})['matches']])

    def test_unified_dedup_and_risk_gate(self):
        demand=evaluate_demand(demand_fixture())
        row=dict(symbol='TEST',venue='NYSE',code='TEST',latest_close=104,
                 demand=demand,structure=demand)
        self.assertEqual(len(setups_for(row)),1)
        self.assertEqual(live_listing(row)['setups'][0]['trigger'],105)
        row['demand']['matches'][0]['trigger']=150
        result=setups_for(row)[0]
        self.assertIsNone(result['trigger'])
        self.assertEqual(result['state'],'structure watchlist')
        self.assertEqual(final_report({'rows':[row,{'symbol':'NONE','status':'missing data'}]})['qualified_listings'],1)

if __name__=='__main__':
    unittest.main()
