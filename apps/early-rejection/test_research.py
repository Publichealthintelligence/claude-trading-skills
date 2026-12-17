import unittest
from datetime import date,timedelta
from research import discover,ranked,STRONG,RANK_WEIGHTS
from research_examples import DATA,history

def synthetic(last):
    candles=[(110,112,108,110,100)]*20+[(105,107,103,104,100),(103,105,101,102,100),(102,104,100,103,100),(104,108,103,107,100),(108,113,107,112,100),(112,114,109,111,100),(110,111,105,106,100),(105,106,101,102,100),last]
    return [((date(2025,1,1)+timedelta(days=i)).isoformat(),*b) for i,b in enumerate(candles)]
class ResearchTests(unittest.TestCase):
    def test_dated_examples(self):
        for ticker in DATA:
            with self.subTest(ticker=ticker):
                r=discover(history(ticker))
                self.assertIn(r['status'],STRONG,r)
                self.assertEqual(r['status'],'strong_await_pullback')
                self.assertLess(r['support_date'],r['confirmation_date'])
                self.assertGreaterEqual(r['lower_wick_pct'],50)
    def test_pin_red_and_missing_volume(self):
        for c in [(102,103,99.5,102.5,200),(102.5,103,99.5,102.2,150),(102,103,99.5,102.5,None)]:
            s=discover(synthetic(c));self.assertIn(s['status'],STRONG,s)
            if c[-1] is None:self.assertIsNone(s['volume_ratio'])
    def test_ordinary_green(self):
        s=discover(synthetic((102,106,101,104,150)));self.assertNotIn(s['status'],STRONG,s)
    def test_unverified(self):
        s=discover(synthetic((80,81,77,80.5,200)));self.assertEqual(s['status'],'unverified_support',s)
    def test_weak_or_missing(self):
        self.assertNotIn(discover(synthetic((102,106,100,104.5,150)))['status'],STRONG)
        self.assertEqual(discover(synthetic((102,103,99.5,102.5,200))[:10])['status'],'unavailable')
    def test_rank(self):
        s=discover(history('HUT'));r=dict(symbol='AAA',venue='NYSE',code='AAA',groups=['Group','Group'],market_cutoff='2026-12-16',status='evaluated',setups=[s])
        other=dict(r,symbol='BBB',code='BBB')
        out=ranked([r,other]);self.assertEqual(len(out),2);self.assertEqual(out[0][1]['group_context'][0]['strong'],2);self.assertEqual(out[0][1]['rank_score'],round(sum(out[0][1]['score_components'].values()),2));self.assertEqual(sum(RANK_WEIGHTS.values()),100)
        self.assertEqual(len(ranked([dict(r,status='unavailable')])),0)
    def test_weighted_quality_not_entry_status(self):
        strong=discover(history('HUT'))
        weak=dict(strong,status='strong_near_support',support_kind='recent repeated support',independent_touches=1,lower_wick_pct=50,close_position=.65,volume_ratio=.3,distance_pct=2,distance_from_low_pct=2,signal_ohlcv=dict(low=100,close=102),support=100,risk_reward_at_close=None,nearest_resistance=None)
        rows=[dict(symbol=t,venue='NASDAQ',code=t,groups=[],market_cutoff='2026-12-16',status='evaluated',setups=[s]) for t,s in [('HUT',strong),('WEAK',weak)]]
        result=ranked(rows)
        self.assertEqual(result[0][0]['symbol'],'HUT')
        self.assertEqual(result[0][1]['status'],'strong_await_pullback')
        for _,s in result:
            self.assertGreaterEqual(s['rank_score'],0);self.assertLessEqual(s['rank_score'],100)
            for k,v in s['score_components'].items():self.assertTrue(0<=v<=RANK_WEIGHTS[k])
        self.assertEqual(ranked([dict(rows[0],setups=[dict(strong,status='unverified_support')])]),[])
    def test_missing_inputs_and_group_momentum(self):
        row=dict(symbol='A',venue='NASDAQ',code='A',groups=['G'],market_cutoff='2026-12-16',status='evaluated',daily_change_pct=3,setups=[dict(status='strong_near_support',setup='test')])
        others=[dict(row,symbol=t,code=t) for t in ('B','C')]
        s=ranked([row,*others])[0][1]
        self.assertEqual(s['score_components']['group_momentum'],2)
        self.assertEqual(s['score_components']['supply_exhaustion'],0)
        self.assertEqual(s['score_components']['structure'],0)
        self.assertEqual(ranked([row])[0][1]['score_components']['group_momentum'],0)
    def test_reference_scores_preserve_entry_safeguard(self):
        rows=[dict(symbol=t,venue='NASDAQ',code=t,groups=['Reference'],market_cutoff='2026-12-16',status='evaluated',setups=[discover(history(t))]) for t in DATA]
        result=ranked(rows)
        self.assertEqual(len(result),len(DATA))
        self.assertTrue(all(s['status']=='strong_await_pullback' for _,s in result))
        self.assertTrue(all(s['rank_score']>0 for _,s in result))
        self.assertEqual(result[0][0]['symbol'],'HUT')
        self.assertEqual(result[0][1]['structure_evidence']['stage'],'A+')
    def test_structure_replay_and_price_scale_invariance(self):
        bars=history('HUT'); s=discover(bars); e=s['structure_evidence']
        self.assertEqual(e['stage'],'A+')
        self.assertEqual(e['breakout_date'],'2026-12-01')
        self.assertEqual(e['retest_dates'],['2026-12-07','2026-12-14'])
        self.assertFalse(e['retest_of_breakout_level'])
        self.assertLess(e['body_fraction'],.03)
        self.assertLess(e['volume_ratio'],.60)
        for scale in (.1,10):
            scaled=[(d,o*scale,h*scale,l*scale,c*scale,v*3) for d,o,h,l,c,v in bars]
            es=discover(scaled)['structure_evidence']
            self.assertEqual(es['stage'],'A+')
            self.assertEqual(es['retest_dates'],e['retest_dates'])
        row=dict(symbol='UNRELATED',venue='NYSE',code='UNRELATED',status='evaluated',groups=[],setups=[s])
        self.assertGreaterEqual(ranked([row])[0][1]['rank_score'],80)
        hot=[*bars[:-1],(*bars[-1][:-1],bars[-1][-1]*5)]
        self.assertNotEqual(discover(hot)['structure_evidence']['stage'],'A+')
        unknown=[*bars[:-1],(*bars[-1][:-1],None)]
        self.assertNotEqual(discover(unknown)['structure_evidence']['stage'],'A+')
        other=discover(history('CORZ'))
        self.assertEqual(other['structure_evidence']['stage'],'rejection_only')
        row2=dict(row,symbol='OTHER',code='OTHER',setups=[other])
        self.assertEqual(ranked([row2,row])[0][0]['symbol'],'UNRELATED')
        legacy=dict(s);legacy.pop('structure_evidence')
        self.assertLessEqual(ranked([dict(row,setups=[legacy])])[0][1]['rank_score'],20)
if __name__=='__main__':unittest.main()
