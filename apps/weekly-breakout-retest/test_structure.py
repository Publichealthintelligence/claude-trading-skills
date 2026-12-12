import sys
import unittest
from pathlib import Path
from datetime import date, timedelta
sys.path.insert(0, str(Path(__file__).resolve().parent.with_name('weekly-reversal')))
from scanner import Candle
from structure import evaluate_structure, rejection


def fixture(values, start=date(2023,1,6)):
    return [Candle((start+timedelta(weeks=i)).isoformat(),*v) for i,v in enumerate(values)]


def structural_fixture():
    return fixture([(60+i*.5,64+i*.5,58+i*.5,62+i*.5) for i in range(60)]+[
        (94,100,91,96),(96,99,92,94),(94,98,90,95),(95,99,93,96),(96,99,94,97),(97,100,94,96),
        (96,108,95,106),(106,117,105,115),(115,125,111,122),(122,126,111,119),(119,121,107,110),(108,112,100,111)])


def evaluate(rows, volume=True):
    return evaluate_structure(rows,{b.day:100 for b in rows} if volume else {},
                              (date.fromisoformat(rows[-1].day)+timedelta(days=3)).isoformat())


class StructureTests(unittest.TestCase):
    def test_independent_families_and_scores(self):
        rows=structural_fixture()
        report=evaluate(rows)
        self.assertEqual(report['status'],'matched')
        results={x['family']:x for x in report['matches']}
        for family in ('consolidation retest','imbalance retest','structure break retest','moving average retest'):
            self.assertIn(family,results)
            x=results[family]
            self.assertEqual(x['trigger'],112)
            self.assertEqual(x['invalidation'],100)
            self.assertTrue(0<=x['score']<=100)
            self.assertAlmostEqual(x['score'],sum(x['score_components'].values()),places=2)
            self.assertLess(x['origin_week'],x['signal_week'])
        self.assertEqual(results['imbalance retest']['evidence']['zone_low'],100)
        self.assertEqual(results['imbalance retest']['evidence']['zone_high'],105)

    def test_no_touch_no_imbalance_retest(self):
        rows=structural_fixture()
        rows[-2]=rows[-2]._replace(open=120,high=125,low=118,close=119)
        rows[-1]=rows[-1]._replace(open=122,high=130,low=120,close=129)
        self.assertNotIn('imbalance retest',[x['family'] for x in evaluate(rows)['matches']])

    def test_bearish_breakdown_rejected(self):
        rows=structural_fixture()
        rows[-1]=rows[-1]._replace(open=111,high=112,low=81,close=83)
        result=evaluate(rows)
        self.assertEqual(result['status'],'bearish latest week')
        self.assertEqual(result['matches'],[])

    def test_missing_volume_not_fabricated(self):
        result=evaluate(structural_fixture(),False)
        self.assertTrue(result['matches'])
        for x in result['matches']:
            self.assertIsNone(x['volume_ratio'])
            self.assertEqual(x['score_components']['volume'],0)

    def test_alternative_rejection_shapes(self):
        p=Candle('2026-12-04',111,112,105,106)
        for b,kind in [(Candle('2026-12-11',109,112,100,108),'lower wick rejection'),
                       (Candle('2026-12-11',101,111,100,110),'bullish recovery'),
                       (Candle('2026-12-11',100,115,99,113),'bullish recovery')]:
            self.assertEqual(rejection(b,p,100,100)[0],kind)
        self.assertIsNone(rejection(Candle('2026-12-11',112,113,91,92),p,100,100))
        touched=Candle('2026-12-04',105,107,100,104)
        self.assertEqual(rejection(Candle('2026-12-11',106,112,105,111),touched,100,100)[0],'two week recovery')

    def test_rounded_and_horizontal_bases(self):
        for floors,shape in [([100,83,70,76,85,97],'rounded'),([90,91,92,93,94,96],'horizontal')]:
            values=[(p+2,p+9,p,p+4+(i%18)*.15) for i in range(104) for p in [floors[min(5,i*6//104)]]]
            rows=fixture(values+[(102,109,97,108)],date(2024,12,6))
            result=evaluate(rows)
            wide=next(x for x in result['matches'] if x['family']=='wide accumulation')
            self.assertEqual(wide['evidence']['shape'],shape)
            self.assertTrue(all(x['confirmed'] for x in result['context'].values()))

    def test_short_history_not_a_wide_base(self):
        result=evaluate(structural_fixture()[-20:])
        self.assertEqual(result['status'],'insufficient history')
        self.assertFalse(result['matches'])


if __name__=='__main__':
    unittest.main()
