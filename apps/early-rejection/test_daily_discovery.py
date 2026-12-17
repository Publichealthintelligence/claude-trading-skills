import unittest
from datetime import date,timedelta
from daily_discovery import discover
import server

def fixture(last):
    shapes=[(110,112,108,110,100)]*20
    shapes += [(105,107,103,104,100),(103,105,101,102,100),
               (102,104,100,103,100),(104,108,103,107,100),
               (108,113,107,112,100),(112,114,109,111,100),
               (110,111,105,106,100),(105,106,101,102,100),last]
    return [((date(2025,1,1)+timedelta(days=i)).isoformat(),*x) for i,x in enumerate(shapes)]

class DailyDiscoveryTests(unittest.TestCase):
    def test_pin_bar_and_prior_support(self):
        rows=fixture((102,103,99.5,102.5,200))
        r=discover(rows,'no_setup')
        self.assertEqual(r['status'],'daily_candidate',r)
        self.assertEqual(r['support'],100)
        self.assertLess(r['support_date'],r['confirmation_date'])
        self.assertIn('pin bar',r['setup'])
        self.assertIn('sweep',r['setup'])
        self.assertEqual(r['weekly_a1_status'],'no_setup')
        self.assertAlmostEqual(r['volume_ratio'],2)
    def test_red_body_rejection(self):
        r=discover(fixture((102.5,103,99.5,102.2,150)))
        self.assertEqual(r['status'],'daily_candidate',r)
    def test_ordinary_green_not_signal(self):
        r=discover(fixture((102,106,101,105,150)))
        self.assertNotEqual(r['status'],'daily_candidate',r)
    def test_extended_is_watchlist(self):
        r=discover(fixture((106,110,99.5,109,200)))
        self.assertEqual(r['status'],'daily_pullback',r)
    def test_unverified_support(self):
        r=discover(fixture((80,81,77,80.5,200)))
        self.assertEqual(r['status'],'daily_unverified',r)
    def test_missing_history(self):
        self.assertEqual(discover(fixture((102,103,99.5,102.5,200))[:10])['status'],'unavailable')
    def test_no_daily_in_weekly_csv(self):
        r=discover(fixture((102,103,99.5,102.5,200)))
        row=dict(symbol='TEST',company='Example',venue='NYSE',code='TEST',setups=[r])
        self.assertNotIn('TEST',server.compact_csv([row]))
        self.assertIn('TEST',server.discovery_csv([row]))

if __name__=='__main__':unittest.main()
