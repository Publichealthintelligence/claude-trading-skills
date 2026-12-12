import unittest
from datetime import date, timedelta
import run  # establish the shared scanner import path
from scanner import Candle
from wide_base import completed_periods, evaluate_wide_base

def fixture():
    start = date(2024, 12, 6)
    floors = [100,83,70,76,85,97]
    rows = []
    for i in range(104):
        p = floors[min(5, i*6//104)]
        rows.append(Candle((start+timedelta(weeks=i)).isoformat(),p+2,p+9,p,p+4+(i%18)*.15))
    rows.append(Candle((start+timedelta(weeks=104)).isoformat(),102,109,97,108))
    return rows

class WideBaseTests(unittest.TestCase):
    def test_rounded_base_with_bullish_retest(self):
        rows=fixture()
        result=evaluate_wide_base(rows,{b.day:100 for b in rows},'2026-12-07')
        self.assertEqual(result['status'],'matched',result)
        self.assertEqual(result['entry_state'],'bullish retest')
        self.assertEqual(result['trigger'],109)
        self.assertEqual(result['invalidation'],97)
        self.assertTrue(all(x['confirmed'] for x in result['context'].values()))

    def test_bearish_latest_week_not_eligible(self):
        rows=fixture()
        rows[-1]=rows[-1]._replace(open=108,high=109,low=90,close=91)
        self.assertNotEqual(evaluate_wide_base(rows,{},'2026-12-07')['status'],'matched')

    def test_short_history_cannot_qualify(self):
        self.assertEqual(evaluate_wide_base(fixture()[-30:],{},'2026-12-07')['status'],'insufficient history')

    def test_partial_period_exclusion(self):
        bars=[Candle(d,1,2,1,2) for d in ['2026-01-30','2026-02-27','2026-03-27']]
        self.assertEqual([b.day for b in completed_periods(bars,1,'2026-03-30')],['2026-02-27'])
        self.assertEqual([b.day for b in completed_periods(bars,1,'2026-04-01')],['2026-02-27','2026-03-27'])

    def test_missing_volume_does_not_prevent_structure_match(self):
        rows=fixture()
        self.assertEqual(evaluate_wide_base(rows,{},'2026-12-07')['status'],'matched')

if __name__ == '__main__':
    unittest.main()
