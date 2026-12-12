import unittest
from datetime import date, timedelta
from scanner import Candle, daily_pattern, screen
from reversal_settings import parse


class HiveTests(unittest.TestCase):
    def test_generic_does_not_preempt_hive(self):
        rows = [Candle(f'2026-12-0{i+1}', *x) for i, x in enumerate([
            (104, 106, 102, 105), (103, 105, 100, 102),
            (101, 104, 98, 102), (99, 103, 95, 100),
            (102, 103, 99, 100), (99, 100, 95.5, 96),
            (96, 101, 95.8, 100)])]
        generic = daily_pattern(rows, 3, parse({}))
        self.assertEqual(generic.kind, 'daily sweep and reclaim')
        hive = daily_pattern(rows, 3, parse({'hive_only': True}))
        self.assertEqual(hive.formed, 6)
        self.assertEqual(hive.trigger, 101)
        self.assertTrue(hive.kind.startswith('HIVE sequence'))
        self.assertIsNone(daily_pattern(rows[:6], 3, parse({'hive_only': True})))

    def weekly_fixture(self):
        start = date(2026, 10, 16)
        prior = [Candle((start + timedelta(weeks=i)).isoformat(), 100, 110, 95, 103)
                 for i in range(8)]
        return prior + [Candle(f'2026-12-{7+i:02}', *x) for i, x in enumerate([
            (103, 105, 99, 100), (99, 100, 94, 96), (96, 104, 95, 102),
            (102, 103, 97, 101), (101, 103, 100, 102)])]

    def test_original_weekly_context_and_fixed_trigger(self):
        rows = self.weekly_fixture()
        rules = parse({'hive_only': True})
        result = screen(rows, rules)
        self.assertEqual(result['status'], 'matched')
        self.assertTrue(result['pattern'].startswith('HIVE sequence'))
        self.assertEqual(result['trigger'], 104)
        self.assertEqual(result['weekly_invalidation'], 94)
        rows[-1] = rows[-1]._replace(high=105)
        result = screen(rows, rules)
        self.assertEqual(result['status'], 'already triggered')
        self.assertEqual(result['trigger'], 104)

    def test_settings_preserve_legacy_mode(self):
        self.assertFalse(parse({})['hive_only'])
        with self.assertRaises(ValueError):
            parse({'hive_only': 1})


if __name__ == '__main__':
    unittest.main()
