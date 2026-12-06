import unittest
from datetime import date, timedelta
from unittest.mock import patch

import run
from retest import Rules, evaluate
from scanner import Candle


def sample():
    candles = [(90, 95, 85, 91)] * 7
    candles += [(94, 108, 93, 106), (106, 121, 105, 119), (119, 138, 116, 132)]
    candles += [(112, 123, 104, 106), (106, 116, 104, 110), (110, 121, 98, 107),
                (114, 118, 101, 113), (116, 123, 97, 123)]
    start = date(2026, 8, 28)
    rows = [Candle((start + timedelta(weeks=i)).isoformat(), *values)
            for i, values in enumerate(candles)]
    volume = {x.day: 100 for x in rows}
    volume[rows[-1].day] = 300
    return rows, volume


class RetestTests(unittest.TestCase):
    def test_reference_shape(self):
        rows, volume = sample()
        result = evaluate(rows, volume)
        self.assertEqual(result['status'], 'matched')
        self.assertEqual(result['support'], 98)
        self.assertEqual(result['resistance'], 95)
        self.assertEqual(result['volume_ratio'], 3)
        self.assertEqual(evaluate(rows, {})['status'], 'volume unverified')

    def test_misses_prior_high(self):
        rows, volume = sample()
        rows[-1] = rows[-1]._replace(high=118, close=118)
        self.assertEqual(evaluate(rows, volume)['status'], 'failed screen')

    def test_no_prior_impulse(self):
        rows, volume = sample()
        rows[7] = rows[7]._replace(close=95)
        rows[8] = rows[8]._replace(close=105)
        rows[9] = rows[9]._replace(close=116)
        self.assertEqual(evaluate(rows, volume)['status'], 'failed screen')

    def test_full_template_is_used_by_default(self):
        self.assertGreater(len(run.feeds.universe(run.feeds.csv_values(
            run.TEMPLATE.read_text(encoding='utf-8-sig')))), 2000)
        with patch.object(run.feeds, 'yahoo', side_effect=OSError('offline')), patch.object(
                run.feeds, 'stock_analysis', side_effect=OSError('offline')):
            report = run.scan('2026-12-06', symbols=['RBRK'])
        self.assertEqual(report['input_listings'], 1)
        self.assertEqual(report['counts'], {'missing data': 1})


if __name__ == '__main__':
    unittest.main()
