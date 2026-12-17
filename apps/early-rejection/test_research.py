import unittest
from datetime import date,timedelta
from research import discover,ranked,STRONG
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
        out=ranked([r,other]);self.assertEqual(len(out),2);self.assertEqual(out[0][1]['group_context'][0]['strong'],2);self.assertEqual(out[0][1]['rank_score'],round(s['quality_score']+2,2))
        self.assertEqual(len(ranked([dict(r,status='unavailable')])),0)
if __name__=='__main__':unittest.main()
