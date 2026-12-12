import unittest
from scanner import Candle
from signal_ohlcv import SignalCandles

class SignalCandleTests(unittest.TestCase):
    def setUp(self):
        self.bars = [Candle('2026-11-27', 9, 11, 8, 10),
                     Candle('2026-11-30', 10, 13, 9, 12),
                     Candle('2026-12-01', 12, 15, 11, 13),
                     Candle('2026-12-04', 13, 16, 10, 15),
                     Candle('2026-12-11', 15, 18, 14, 17)]
        self.volume = dict(zip((b.day for b in self.bars), [80, 100, 0, 300, 500]))

    def test_signal_week_not_latest(self):
        e = SignalCandles(self.bars, self.volume).get('2026-12-04')
        self.assertEqual([e[k] for k in ('open','high','low','close','volume')], [10,16,9,15,400])
        self.assertEqual(e['expected_sessions'], 3)
        self.assertAlmostEqual(e['lower_wick_pct'], 100/7)
        self.assertAlmostEqual(e['closing_position_pct'], 600/7)

    def test_missing_volume_and_zero_are_distinct(self):
        del self.volume['2026-12-01']
        e = SignalCandles(self.bars,self.volume).get('2026-12-04')
        self.assertIsNone(e['volume'])
        self.assertEqual(e['volume_status'], 'unverified')
        self.assertEqual(e['volume_sessions'], 2)
        self.assertEqual(e['close'], 15)

    def test_daily_and_missing_signal(self):
        index = SignalCandles(self.bars,self.volume)
        self.assertEqual(index.get('2026-12-01','daily')['volume'], 0)
        self.assertIsNone(index.get('2026-12-02'))
        self.assertIsNone(index.get('2026-12-11','monthly'))

    def test_monthly_matches_completed_period(self):
        daily=[Candle('2026-10-30',8,10,7,9)]+self.bars
        volume=dict(self.volume, **{'2026-10-30':50})
        index=SignalCandles(daily,volume,'2026-12-14')
        e=index.get('2026-11-30','monthly')
        self.assertEqual([e[k] for k in ('open','high','low','close','volume')], [9,13,8,12,180])
        self.assertIsNone(index.get('2026-12-11','monthly'))
        item={'signal_week':'2026-11-30','evidence':{'timeframe':'monthly'}}
        self.assertEqual(index.attach({'matches':[item]})['matches'][0]['signal_ohlcv'],e)

if __name__ == '__main__':
    unittest.main()
