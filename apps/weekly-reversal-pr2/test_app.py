from datetime import date, timedelta
import unittest
from unittest.mock import patch

import app
import feeds
from scanner import Candle, aggregate, daily_pattern, trade_return


class ScannerTests(unittest.TestCase):
    def test_short_week_aggregation_and_missing_session(self):
        cutoff, ends, sessions = feeds.exchange_sessions('NYSE', '2026-11-28')
        self.assertEqual(cutoff, '2026-11-27')
        self.assertNotIn('2026-11-26', sessions)
        days = sessions[-90:]
        clean = feeds.verified_bars([[d, 7, 9, 6, 8] for d in days], cutoff, sessions, ends)
        self.assertEqual(aggregate(clean)[-1], Candle(cutoff, 7, 9, 6, 8))
        with self.assertRaisesRegex(feeds.FeedError, 'Missing 1 exchange'):
            feeds.verified_bars([[d, 7, 9, 6, 8] for d in days if d != '2026-11-25'],
                                cutoff, sessions, ends)

    def test_first_hive_trigger_cannot_be_replaced(self):
        days = [(date(2026, 12, 1) + timedelta(days=i)).isoformat() for i in range(6)]
        bars = [Candle(d, *values) for d, values in zip(days, [
            (12, 13, 11, 12), (12, 12.1, 11.5, 11.6), (11.3, 11.4, 10, 10.2),
            (10.3, 11, 10.1, 10.8), (10.8, 12, 10.7, 11.8), (11.8, 12, 11.4, 11.9),
        ])]
        setup = daily_pattern(bars, 2)
        self.assertEqual(setup.kind, 'HIVE sequence, full gap')
        self.assertEqual(setup.trigger, 11)
        self.assertGreater(bars[4].high, setup.trigger)

    def test_gap_entry_and_ambiguous_stop_first(self):
        bars = [Candle('2026-12-07', 12, 25, 8, 15)] * 10
        self.assertAlmostEqual(trade_return(bars, 10, 9), 9 / 12 - 1 - .002)

    def test_group_focus_counts_all_matches_and_excludes_untested_from_rate(self):
        rows = [
            dict(symbol='AAA', groups=['Chips'], status='matched'),
            dict(symbol='BBB', groups=['Chips'], status='failed screen'),
            dict(symbol='CCC', groups=['Chips'], status='missing data'),
            dict(symbol='DDD', groups=['Chips'], status='excluded instrument'),
        ]
        self.assertEqual(app.group_focus(rows, rows[:1]), [
            dict(group='Chips', eligible=3, evaluated=2, matches=1,
                 best_symbol='AAA', match_pct=50.0),
        ])

    def test_saved_feed_only_scans_current_universe(self):
        sheet = [['Stock Name', 'Ticker', 'Group', 'Instrument Type', 'Exchange / Currency'],
                 ['Example', 'AAA', 'Group 1', 'Stock', 'NYSE:AAA'],
                 ['Example', 'AAA', 'Group 2', 'Stock', 'NYSE:AAA'],
                 ['Fund', 'BBB', 'Closed End Funds', 'Stock', 'NYSE:BBB']]
        _, _, sessions = feeds.exchange_sessions('NYSE', '2026-12-06')
        bars = [[day, 8, 9, 7, 8] for day in sessions[-90:]]
        saved = {('NYSE', 'AAA'): ('USD', bars), ('NYSE', 'OLD'): ('USD', bars)}
        with patch.object(feeds, 'yahoo', side_effect=AssertionError('unexpected online call')):
            report = app.run(sheet, '2026-12-06', saved)
        self.assertEqual(report['input_listings'], 2)
        self.assertEqual(report['counts'], {'failed screen': 1, 'excluded instrument': 1})
        self.assertEqual(report['rows'][0]['groups'], ['Group 1', 'Group 2'])


if __name__ == '__main__':
    unittest.main()
