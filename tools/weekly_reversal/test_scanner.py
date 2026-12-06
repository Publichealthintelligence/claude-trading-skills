from datetime import date, datetime, timedelta, timezone
import unittest

from patterns import Bar, daily_pattern, detect, weekly_context
from scan import cutoff, provider_symbol, universe, weekly_bars
from study import trade_outcome


START = date(2025, 1, 3)


def bar(offset, o, h, l, c):
    return Bar(START + timedelta(days=offset), o, h, l, c)


class ScannerTests(unittest.TestCase):
    def test_weekly_sweep_below_prior_support(self):
        weeks = [bar(i * 7, 110, 120, 100, 111) for i in range(8)]
        weeks.append(bar(56, 105, 116, 97, 112))
        family, candle, support = weekly_context(weeks)
        self.assertEqual((family, candle.low, support), ("Sweep and reclaim", 97, 100))

    def test_rejects_bearish_weekly_close_at_low(self):
        weeks = [bar(i * 7, 110, 120, 100, 111) for i in range(8)]
        weeks.append(bar(56, 112, 116, 97, 98))
        self.assertIsNone(weekly_context(weeks))

    def test_daily_gap_classified(self):
        bars = [bar(1, 110, 111, 104, 106), bar(2, 103, 103, 98, 99), bar(3, 100, 109, 99, 108)]
        self.assertEqual(daily_pattern(bars, 2, 5), ("HIVE daily sequence (full gap)", 0))

    def test_crossed_trigger_is_not_a_new_alert(self):
        weeks = [bar(i * 7, 110, 120, 100, 111) for i in range(8)]
        weeks.append(bar(56, 105, 116, 97, 112))
        bars = [bar(i, 104, 109, 103, 104) for i in range(45, 52)]
        bars += [bar(52, 108, 113, 105, 106), bar(53, 104, 105, 97, 100),
                 bar(54, 101, 112, 100, 111), bar(55, 112, 114, 108, 110),
                 bar(56, 111, 112, 108, 112)]
        self.assertEqual(detect(bars, weeks)["state"], "already_triggered")

    def test_market_holiday_and_incomplete_week(self):
        thursday = datetime(2025, 11, 27, 18, tzinfo=timezone.utc)
        saturday = datetime(2025, 11, 29, 18, tzinfo=timezone.utc)
        self.assertEqual(cutoff("XNYS", thursday), date(2025, 11, 21))
        self.assertEqual(cutoff("XNYS", saturday), date(2025, 11, 28))
        dates = [24, 25, 26, 28]
        bars = [Bar(date(2025, 11, d), 100, 110, 90, 104) for d in dates]
        self.assertEqual(len(weekly_bars(bars, "XNYS")), 1)
        self.assertEqual(weekly_bars(bars[:-1], "XNYS"), [])

    def test_deduplicates_and_preserves_exchange(self):
        rows = [["Stock Name", "Ticker", "Group"], ["Hive", "TSX:HIVE", "One"], ["Hive", "TSX:HIVE", "Two"]]
        self.assertEqual(universe(rows)["TSX:HIVE"]["groups"], {"One", "Two"})
        self.assertEqual(provider_symbol("TSX:HIVE"), ("HIVE.TO", "XTSE"))

    def test_gap_entry_and_stop_first(self):
        future = [bar(1, 110, 140, 90, 132)]
        self.assertAlmostEqual(trade_outcome(future, 100, 95), 100 * (95/110 - 1 - .002))


if __name__ == "__main__":
    unittest.main()
