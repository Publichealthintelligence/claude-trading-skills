import unittest
from datetime import date,timedelta
from scanner import Candle
from macro_amr import evaluate_amr

class MacroAMRTests(unittest.TestCase):
    def fixture(self):
        raw=[]
        for i in range(39):
            low=25 if i%6==2 else 28
            raw.append((30,31,low,30))
        raw += [(27,28,22,23),(23,25,21,22),(22,26,22,25),(25,26,23,24),(24,25,22,23),(23,24,21.5,22),(22,29,22,28),(28,29,25.2,28.5)]
        return [Candle((date(2024,1,5)+timedelta(weeks=i)).isoformat(),*x) for i,x in enumerate(raw)]
    def test_sequence(self):
        bars=self.fixture()
        result=evaluate_amr(bars,{}, {})
        self.assertEqual(result['status'],'matched')
        self.assertEqual(result['matches'][0]['trigger'],29)
    def test_no_rejection(self):
        bars=self.fixture()[:-1]
        self.assertFalse(evaluate_amr(bars,{}, {})['matches'])
    def test_crossed(self):
        bars=self.fixture()
        bars.append(Candle((date.fromisoformat(bars[-1].day)+timedelta(weeks=1)).isoformat(),29,40,28,39))
        self.assertFalse(evaluate_amr(bars,{}, {})['matches'])
    def test_short_history(self):
        self.assertEqual(evaluate_amr(self.fixture()[-10:],{}, {})['status'],'insufficient history')

    def test_risk_above_limit_is_rejected(self):
        bars=self.fixture()
        bars[-1]=bars[-1]._replace(low=25)
        self.assertFalse(evaluate_amr(bars,{}, {})['matches'])
    def test_base_below_two_atr_range_is_rejected(self):
        bars=self.fixture()
        bars[:39]=[b._replace(high=34) for b in bars[:39]]
        self.assertFalse(evaluate_amr(bars,{}, {})['matches'])

if __name__=='__main__':
    unittest.main()
