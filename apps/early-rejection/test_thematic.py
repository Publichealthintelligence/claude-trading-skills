import unittest
from unittest.mock import patch
from research_data import universe, evaluate_etf, weekly_performance, TEMPLATE
from research import ranked, sector_focus
from thematic import reports, catalogue, active_rows, scan_order
import feeds

class ThematicTests(unittest.TestCase):
    def test_universe_and_unchanged_groups(self):
        original=feeds.universe(feeds.csv_values(TEMPLATE.read_text(encoding='utf-8-sig')))
        rows=universe()
        retained=active_rows(original)
        self.assertEqual(len(original)-len(retained),5)
        self.assertEqual(len(rows),len(retained)+125)
        self.assertEqual([{k:v for k,v in r.items() if k!='themes'} for r in rows[:len(retained)]],retained)
        self.assertFalse(set(catalogue()['excluded_symbols']) & {r['symbol'] for r in rows})
        self.assertEqual(len({(r['venue'],r['code']) for r in rows}),len(rows))
        result=reports([],rows)
        self.assertEqual(len(result['etfs']),106)
        self.assertEqual(len(result['sector_etfs']),11)
        self.assertEqual(len(result['market_etfs']),8)
        self.assertEqual({r['symbol'] for r in result['sector_etfs']},{'XLB','XLC','XLE','XLF','XLI','XLK','XLP','XLRE','XLU','XLV','XLY'})
        self.assertTrue(all(r['instrument']=='ETF' for r in scan_order(rows)[:125]))
        self.assertEqual(scan_order(rows)[125:],rows[:len(retained)])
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
            self.assertAlmostEqual(result['weekly_change_pct'],10)
            self.assertEqual(result['weekly_session'],'2026-12-21')
            self.assertEqual(result['weekly_base_session'],'2026-12-18')
            self.assertEqual(ranked([result]),[])
            self.assertEqual(sector_focus([result]),[])
            cache.return_value.get.return_value=('Yahoo Finance','USD',bars[:-1],'https://example.com','verified cache')
            self.assertEqual(evaluate_etf(row,'2026-12-21')['status'],'unavailable')

    def test_removed_symbols_hidden_from_saved_results(self):
        import research_server as server
        rows=[dict(symbol=x,venue='NYSE',code=x,status='unavailable',setups=[]) for x in catalogue()['excluded_symbols']]
        live=dict(symbol='HUT',venue='NASDAQ',code='HUT',status='unavailable',setups=[])
        saved=dict(rows=rows+[live],done=6,total=2226,running=False,partial=True)
        old=server.snapshot()
        try:
            with patch.object(server,'saved',return_value=saved):
                self.assertTrue(server.restore())
                actual=server.snapshot()
                self.assertEqual(actual['rows'],[live])
                self.assertEqual(actual['done'],1)
                self.assertEqual(actual['total'],len(universe()))
                self.assertTrue(actual['restored'])
                self.assertEqual(len(saved['rows']),6)
            self.assertEqual(server.response_data(saved)['rows'],[live])
        finally:
            server.state.clear()
            server.state.update(old)
