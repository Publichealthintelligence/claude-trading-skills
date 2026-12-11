import unittest
from scanner import Candle, bullish_rejection

class BullishGateTests(unittest.TestCase):
    def test_bearish_breakdown(self):
        self.assertFalse(bullish_rejection(Candle('2026-12-11', 45, 46, 39, 39.98), 43))
    def test_bearish_close_near_low(self):
        self.assertFalse(bullish_rejection(Candle('2026-12-11', 114, 115, 107, 107.92), 106))
    def test_bullish_pin(self):
        self.assertTrue(bullish_rejection(Candle('2026-12-11', 104, 106, 96, 105), 100))
    def test_red_pin_can_reclaim(self):
        self.assertTrue(bullish_rejection(Candle('2026-12-11', 105, 106, 96, 104), 100))
    def test_no_support_recovery(self):
        self.assertFalse(bullish_rejection(Candle('2026-12-11', 104, 106, 96, 105), 105))

if __name__ == '__main__':
    unittest.main()
