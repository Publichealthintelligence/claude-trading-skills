import unittest
from datetime import date, timedelta
from unittest.mock import patch
from scanner import Candle
import replay_structure as replay


class ReplayTests(unittest.TestCase):
    def test_future_prices_are_not_supplied_to_detector(self):
        raw=[['2026-12-04',10,12,9,11,100],
             ['2026-12-07',11,100,1,99,10000]]
        seen=[]
        def verify(rows, cutoff, sessions, ends):
            seen.extend(rows)
            return [Candle(*rows[0])]
        with patch.object(replay.feeds,'exchange_sessions',return_value=('2026-12-04',{'2026-12-04'},['2026-12-04'])), patch.object(replay.feeds,'verified_bars',side_effect=verify), patch.object(replay.feeds,'next_exchange_session',return_value='2026-12-07'), patch.object(replay,'evaluate_structure',return_value={'status':'no qualifying structure','matches':[]}) as evaluate, patch.object(replay,'future_bars',return_value=[]):
            result=replay.replay_case({'venue':'NYSE','code':'TEST','signal_week':'2026-12-04','forbidden_families':['imbalance retest']},raw)
        self.assertEqual(seen,[raw[0][:5]])
        self.assertEqual(evaluate.call_args.args[1],{'2026-12-04':100})
        self.assertTrue(result['recognition_pass'])

    def test_ambiguous_intraday_entry_and_stop_not_reported_as_profit(self):
        setup=dict(trigger=12,invalidation=10)
        future=[Candle((date(2026,12,7)+timedelta(days=i)).isoformat(),11,15,9,14) for i in range(15)]
        self.assertEqual(replay.outcomes(setup,future)['status'],'ambiguous entry and stop')
        self.assertEqual(replay.outcomes(setup,future[:3])['status'],'insufficient future sessions')

    def test_stop_first_when_both_stop_and_target_touched(self):
        setup=dict(trigger=12,invalidation=10)
        future=[Candle('2026-12-07',12.1,17,9,15)]+[Candle((date(2026,12,8)+timedelta(days=i)).isoformat(),12,13,11,12) for i in range(14)]
        result=replay.outcomes(setup,future)
        self.assertEqual(result['status'],'closed')
        self.assertEqual(result['reason'],'stop')
        self.assertLess(result['net_pct'],0)


if __name__=='__main__':
    unittest.main()
