"""Regression coverage for the mandatory weekly support gate."""
import unittest
from datetime import date,timedelta
from scanner import Candle
from weekly_support import detect,archive_legacy,VERSION
from lifecycle import ELIGIBLE
from unified import final_report

def bars():
    start=date(2024,1,5)
    def c(i,o,h,l,close):
        return Candle((start+timedelta(weeks=i)).isoformat(),o,h,l,close)
    return [c(0,106,108,104,106),c(1,106,108,103,105),
        c(2,104,106,102,104),c(3,102,104,100,103),c(4,105,109,104,108),
        c(5,108,113,107,111)]+[c(i,111,113,109,111) for i in range(6,12)]+[
        c(12,111,112,106,108),c(13,108,109,104,105),c(14,101.5,103,99,101.8)]

def scan(b,cutoff=None):
    return detect(b,{x.day:1000 for x in b},cutoff or b[-1].day,b[-1].day)

class WeeklySupportTests(unittest.TestCase):
    def test_fresh_rejection_at_original_support(self):
        b=bars()
        x,=scan(b)
        self.assertEqual(x['support'],100)
        self.assertEqual(x['origin_week'],b[3].day)
        self.assertEqual(x['evidence']['departure_week'],b[4].day)
        self.assertEqual(x['lifecycle_version'],VERSION)
        self.assertTrue(x['actionable'])
        self.assertLessEqual(x['latest_close'],x['entry_zone_high'])

    def test_developing_week_not_confirmed(self):
        b=bars()
        x,=scan(b,b[-2].day)
        self.assertEqual(x['weekly_retest_stage'],'developing weekly rejection')
        self.assertFalse(x['actionable'])
        self.assertIsNone(x['confirmation_date'])
        self.assertEqual(x['signal_ohlcv']['volume_status'],'partial week')

    def test_rejection_far_above_support_is_not_eligible(self):
        b=bars()
        b[-1]=b[-1]._replace(open=106,high=108,low=104.5,close=107)
        self.assertEqual(scan(b),[])

    def test_already_extended_and_returned_not_fresh(self):
        b=bars()
        d=date.fromisoformat(b[-1].day)
        b += [Candle((d+timedelta(days=3)).isoformat(),102,108,101,107),
              Candle((d+timedelta(days=4)).isoformat(),102,103,100,101)]
        self.assertEqual(scan(b,b[-3].day),[])

    def test_support_failed(self):
        b=bars()
        b[-1]=b[-1]._replace(open=101,high=102,low=94,close=95)
        self.assertEqual(scan(b),[])

    def test_no_rejection_no_entry(self):
        b=bars()
        b[-1]=b[-1]._replace(open=103,high=104,low=99,close=100)
        self.assertEqual(scan(b),[])

    def test_stale_market_cutoff_not_accepted(self):
        b=bars()
        self.assertEqual(detect(b,{},b[-1].day,'2025-01-01'),[])

    def test_other_timeframes_and_legacy_cannot_bypass_gate(self):
        item={'family':'daily retest','state':'entry confirmed and actionable','eligible':True,'actionable':True}
        archived,=archive_legacy([item])
        self.assertFalse(archived['eligible'])
        self.assertNotIn(archived['state'],ELIGIBLE)
        row=dict(symbol='TEST',venue='NYSE',code='TEST',lifecycle_setups=[archived])
        self.assertEqual(final_report({'rows':[row]})['qualified_listings'],0)

    def test_future_bars_cannot_change_historical_result(self):
        b=bars()
        old=detect(b,{},b[-1].day,b[-1].day)
        future=b+[Candle('2025-01-03',105,110,95,107)]
        self.assertEqual(old,detect(future,{},b[-1].day,b[-1].day))

if __name__=='__main__':
    unittest.main()
