import unittest
from scanner import Candle, bearish_week, screen

class BullishGateTests(unittest.TestCase):
    def test_bearish_breakdown(self):
        self.assertTrue(bearish_week(Candle('2026-12-11', 45, 46, 39, 39.98)))
    def test_bearish_close_near_low(self):
        self.assertTrue(bearish_week(Candle('2026-12-11', 114, 115, 107, 107.92)))
    def test_bullish_pin(self):
        self.assertFalse(bearish_week(Candle('2026-12-11', 104, 106, 96, 105)))
    def test_red_pin_can_reclaim(self):
        self.assertFalse(bearish_week(Candle('2026-12-11', 105, 106, 96, 104)))
    def test_bullish_displacement(self):
        self.assertFalse(bearish_week(Candle('2026-12-11', 100, 111, 99, 110)))
    def test_latest_bearish_candle_blocks_screen(self):
        result = screen([Candle('2026-12-11', 45, 46, 39, 39.98)])
        self.assertEqual(result['status'], 'failed screen')
        self.assertIn('bearish', result['reason'])

if __name__ == '__main__':
    unittest.main()
