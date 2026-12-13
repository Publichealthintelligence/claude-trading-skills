import unittest
from datetime import date,timedelta
from scanner import Candle
from lifecycle import classify,ranking,ELIGIBLE,secondary_retest
from unified import setups_for,final_report
from accumulation_absorption import evaluate_asa
from validation_replay import evaluate_forward
from unittest.mock import patch
import feeds

def candle(i,o,h,l,c):
    return Candle((date(2024,1,1)+timedelta(days=i)).isoformat(),o,h,l,c)

def history():
    return [candle(i,99,101,97,100) for i in range(25)]

def candidate(bars,close=False,family='accumulation sweep bullish reclaim'):
    return dict(family=family,state='confirmed reclaim' if close else 'pending breakout',
        score=85,signal_week=bars[-1].day,origin_week=bars[0].day,
        support=95,invalidation=95,trigger=None if close else 100,
        evidence={'entry_confirmation_close':100} if close else {})

class LifecycleTests(unittest.TestCase):
    def test_close_confirmation_and_new_secondary(self):
        b=history()
        self.assertEqual(classify(candidate(b,True),b,{})['state'],'entry confirmed and actionable')
        self.assertEqual(classify(candidate(b,True,'post-recovery selling pressure absorption'),b,{})['state'],'valid retest or secondary entry')

    def test_crossed_then_returned_cannot_be_fresh(self):
        b=history(); x=candidate(b)
        later=b+[candle(25,100,110,99,108),candle(26,108,109,99,100)]
        r=classify(x,later,{})
        self.assertEqual(r['state'],'entry missed')
        self.assertFalse(r['actionable'])
        self.assertEqual(r['first_trigger_date'],later[-2].day)

    def test_independent_retest_after_old_entry_missed(self):
        b=history()
        x=candidate(b,True)
        later=b+[candle(25,100,110,99,108),candle(26,108,112,105,110),
                 candle(27,110,111,98,99),candle(28,101,104,98,103)]
        old=classify(x,later,{})
        self.assertEqual(old['state'],'entry missed')
        fresh=secondary_retest(old,later,{})
        self.assertIsNotNone(fresh)
        self.assertEqual(fresh['state'],'valid retest or secondary entry')
        self.assertEqual(fresh['entry_trigger'],103)
        self.assertNotEqual(old['opportunity_id'],fresh['opportunity_id'])
        self.assertEqual(fresh['evidence']['original_confirmation_date'],b[-1].day)
        later[-1]=later[-1]._replace(open=100,low=99.9,high=104,close=103)
        self.assertIsNone(secondary_retest(classify(x,later,{}),later,{}))

    def test_early_daily_trigger_before_weekly_confirmation_is_missed(self):
        b=history()
        x=candidate(b)
        x['evidence']['first_crossing']=b[-2].day
        self.assertEqual(classify(x,b,{})['state'],'entry missed')

    def test_stop_hit_even_if_close_recovers(self):
        b=history();x=candidate(b,True)
        r=classify(x,b+[candle(25,100,102,94,101)],{})
        self.assertEqual(r['state'],'setup invalidated')

    def test_fresh_breakout_after_older_formation(self):
        b=history();x=candidate(b)
        later=b+[candle(i,98,99.5,97,99) for i in range(25,33)]+[candle(33,99,102,98,101)]
        r=classify(x,later,{})
        self.assertTrue(r['actionable'])
        self.assertEqual(r['sessions_since_confirmation'],9)
        self.assertEqual(r['sessions_since_trigger'],0)
        self.assertEqual(r['first_trigger_date'],later[-1].day)

    def test_expired_pending_trigger_not_renewed(self):
        b=history();x=candidate(b)
        later=b+[candle(i,98,99.5,97,99) for i in range(25,46)]+[candle(46,99,102,98,101)]
        self.assertEqual(classify(x,later,{})['state'],'entry missed')

    def test_age_does_not_reset_trigger(self):
        b=history();x=candidate(b,True)
        later=b+[candle(i,100,101,99,100) for i in range(25,32)]
        r=classify(x,later,{})
        self.assertEqual(r['state'],'entry missed')
        self.assertEqual(r['confirmation_date'],b[-1].day)
        self.assertEqual(r['sessions_since_confirmation'],7)

    def test_pending_and_approaching(self):
        b=history();x=candidate(b)
        b[-1]=b[-1]._replace(close=99)
        self.assertEqual(classify(x,b,{})['state'],'awaiting confirmation')
        b[-1]=b[-1]._replace(low=95.5,close=96)
        self.assertEqual(classify(x,b,{})['state'],'approaching entry zone')

    def test_no_trigger_no_current_opportunity(self):
        b=history();x=candidate(b)
        x['trigger']=None
        self.assertNotIn(classify(x,b,{})['state'],ELIGIBLE)

    def test_future_data_cannot_change_past_classification(self):
        b=history();x=candidate(b,True)
        future=b+[candle(25,100,120,90,115)]
        self.assertEqual(classify(x,b,{}),classify(x,future,{},as_of=b[-1].day))

    def test_frozen_zone_not_widened_by_future_volatility(self):
        b=history();x=candidate(b,True)
        r=classify(x,b,{})
        later=classify(x,b+[candle(25,100,120,96,118)],{})
        self.assertEqual(r['entry_zone_high'],later['entry_zone_high'])
        self.assertEqual(r['confirmation_atr'],later['confirmation_atr'])

    def test_no_invented_resistance(self):
        b=history();b[-1]=b[-1]._replace(high=106,close=105)
        x=candidate(b,True);x['evidence']['entry_confirmation_close']=105
        r=classify(x,b,{})
        self.assertIsNone(r['nearest_resistance'])
        self.assertIsNone(r['reward_risk'])

    def test_same_bar_entry_and_stop_is_conservative(self):
        b=history()
        x=classify(candidate(b),b,{})
        outcome=evaluate_forward(x,[candle(25,99,102,94,101)])
        self.assertIsNotNone(outcome)
        self.assertTrue(outcome['ambiguous_entry_stop'])
        self.assertLess(outcome['net_return_pct'],0)

    def test_scan_integrates_latest_daily_data(self):
        from run import scan
        cutoff,ends,sessions=feeds.exchange_sessions('NYSE','2026-12-09',history_days=3000,completed_daily=True)
        records=[[d,100,102,98,100,1000] for d in sessions[-800:]]
        listing=dict(symbol='TEST',venue='NYSE',code='TEST',company='Test',
                     instrument='stock',groups=[])
        with patch.object(feeds,'universe',return_value=[listing]),patch.object(feeds,'yahoo',return_value=('Yahoo Finance','USD',records,'https://example.test/chart')):
            report=scan('2026-12-09',symbols=['TEST'],workers=1,include_demand=True,unified_mode=True)
        row=report['rows'][0]
        self.assertEqual(row.get('market_cutoff'),'2026-12-09',row)
        self.assertEqual(row.get('completed_week'),'2026-12-04',row)
        self.assertEqual(row.get('last_candle'),cutoff,row)
        self.assertIn('lifecycle_setups',row)
        self.assertEqual(report['data_coverage']['verified'],1)

    def test_daily_cutoff_not_weekly(self):
        weekly,_,_=feeds.exchange_sessions('NYSE','2026-12-09')
        daily,ends,sessions=feeds.exchange_sessions('NYSE','2026-12-09',completed_daily=True)
        self.assertEqual(weekly,'2026-12-04')
        self.assertEqual(daily,'2026-12-09')
        self.assertIn(weekly,ends)
        self.assertEqual(sessions[-1],daily)

    def test_lifecycle_priority_over_pattern_score(self):
        b=history()
        live=classify(candidate(b,True),b,{})
        stale=classify(candidate(b,True),b+[candle(25,100,110,99,109)],{})
        stale['opportunity_score']=100
        self.assertGreater(ranking(live),ranking(stale))

    def test_complete_audit_retains_missed_without_qualifying(self):
        b=history();x=candidate(b,True)
        expired=classify(x,b+[candle(25,100,110,99,109)],{})
        row=dict(symbol='TEST',venue='NYSE',code='TEST',status='matched',lifecycle_setups=[expired])
        result=final_report({'rows':[row]})
        self.assertEqual(result['qualified_listings'],0)
        self.assertEqual(result['historical_or_developing_listings'],1)
        self.assertEqual(result['rows'][0]['setups'][0]['state'],'overextended')

if __name__=='__main__':
    unittest.main()
