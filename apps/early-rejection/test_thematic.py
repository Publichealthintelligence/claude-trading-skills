import unittest
from unittest.mock import patch
from research_data import universe, evaluate_etf, weekly_performance, TEMPLATE
from research import ranked, sector_focus
from thematic import reports, catalogue
import feeds

class ThematicTests(unittest.TestCase):
    def test_universe_and_unchanged_groups(self):
        original=feeds.universe(feeds.csv_values(TEMPLATE.read_text(encoding='utf-8-sig')))
        rows=universe()
        self.assertEqual(len(rows),len(original)+37)
        self.assertEqual([{k:v for k,v in r.items() if k!='themes'} for r in rows[:len(original)]],original)
        self.assertEqual(len({(r['venue'],r['code']) for r in rows}),len(rows))
        result=reports([],rows)
        self.assertEqual(len(result['etfs']),37)
        self.assertEqual(len({r['symbol'] for r in result['stocks']}),34)
        self.assertTrue(all(r['status']=='not scanned' for r in result['etfs']))
    def test_correct_completed_weeks(self):
        bars=[('2026-12-11',10,10,10,10,100),('2026-12-18',20,20,20,20,100),('2026-12-21',22,22,22,22,100)]
        self.assertEqual(weekly_performance(bars,{'2026-12-11','2026-12-18'})['weekly_change_pct'],100)
        self.assertIsNone(weekly_performance(bars[1:],{'2026-12-11','2026-12-18'})['weekly_change_pct'])
        row=next(r for r in universe() if r['symbol']=='WGMI')
        with patch('research_data.calendar',return_value=('2026-12-21',{'2026-12-11','2026-12-18'}, [b[0] for b in bars])),patch('research_data.store') as cache:
            cache.return_value.get.return_value=('Yahoo Finance','USD',bars,'https://example.com','verified cache')
            result=evaluate_etf(row,'2026-12-21')
            self.assertEqual(result['status'],'thematic evaluated')
            self.assertAlmostEqual(result['daily_change_pct'],10)
            self.assertEqual(result['weekly_change_pct'],100)
            self.assertEqual(result['weekly_session'],'2026-12-18')
            self.assertEqual(ranked([result]),[])
            self.assertEqual(sector_focus([result]),[])
            cache.return_value.get.return_value=('Yahoo Finance','USD',bars[:-1],'https://example.com','verified cache')
            self.assertEqual(evaluate_etf(row,'2026-12-21')['status'],'unavailable')
