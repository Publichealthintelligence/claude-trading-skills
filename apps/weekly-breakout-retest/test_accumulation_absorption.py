import unittest
from datetime import date,timedelta
from scanner import Candle
from accumulation_absorption import evaluate_asa,EARLY,LATE

class ASATests(unittest.TestCase):
    def fixture(self):
        raw=[(100,106,96,102)]*10
        raw += [(102,105,98,101),(101,105,99,103),(103,106,98,102),
                (102,106,99,104),(104,106,98,102),(102,106,99,103)]
        raw += [(103,104,95,98),(98,108,96,106)]
        raw += [(106,112,105,110),(110,118,109,117),(117,124,116,122),
                (122,123,112,114),(114,125,110.5,123)]
        return [Candle((date(2024,1,5)+timedelta(weeks=i)).isoformat(),*x)
                for i,x in enumerate(raw)]
    def families(self,bars,volumes=None):
        return {x['family']:x for x in evaluate_asa(bars,volumes or {},{})['matches']}
    def test_early_reclaim(self):
        b=self.fixture()[:18]
        r=self.families(b)
        self.assertIn(EARLY,r)
        self.assertEqual(r[EARLY]['signal_week'],b[-1].day)
        self.assertEqual(r[EARLY]['state'],'confirmed reclaim')
        self.assertIsNone(r[EARLY]['trigger'])
        self.assertEqual(r[EARLY]['evidence']['entry_confirmation_close'],106)
    def test_second_stage(self):
        b=self.fixture()
        r=self.families(b)
        self.assertIn(LATE,r)
        self.assertEqual(r[LATE]['signal_week'],b[-1].day)
        self.assertEqual(r[LATE]['evidence']['close_above_bearish_open'],1)
        self.assertIsNone(r[LATE]['volume_ratio'])
        self.assertEqual(r[LATE]['state'],'confirmed reclaim')
        self.assertEqual(r[LATE]['evidence']['entry_confirmation_close'],123)
    def test_close_not_above_red_open(self):
        b=self.fixture()
        b[-1]=b[-1]._replace(close=122)
        self.assertNotIn(LATE,self.families(b))
    def test_no_rejection_wick(self):
        b=self.fixture()
        b[-1]=b[-1]._replace(low=113.9)
        self.assertNotIn(LATE,self.families(b))
    def test_first_candle_must_engulf(self):
        b=self.fixture()[:18]
        b[-1]=b[-1]._replace(open=99)
        self.assertNotIn(EARLY,self.families(b))
    def test_no_sweep(self):
        b=self.fixture()
        b[16]=b[16]._replace(low=98)
        self.assertNotIn(EARLY,self.families(b[:18]))
        self.assertNotIn(LATE,self.families(b))
    def test_crossed_signal_not_pending(self):
        b=self.fixture()
        b.append(Candle((date.fromisoformat(b[-1].day)+timedelta(weeks=1)).isoformat(),123,132,120,130))
        r=self.families(b)
        self.assertIn(LATE,r)
        self.assertIsNone(r[LATE]['trigger'])
    def test_invalidated(self):
        b=self.fixture()
        b.append(Candle((date.fromisoformat(b[-1].day)+timedelta(weeks=1)).isoformat(),123,124,110,112))
        self.assertNotIn(LATE,self.families(b))
    def test_volume_is_evidence_not_gate(self):
        b=self.fixture()
        r=self.families(b,{x.day:100 for x in b})
        self.assertEqual(r[LATE]['volume_ratio'],1)
        self.assertIn(LATE,self.families(b))

if __name__=='__main__':
    unittest.main()
