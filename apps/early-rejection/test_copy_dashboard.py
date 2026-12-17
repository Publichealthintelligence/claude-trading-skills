"""Clipboard dashboard contract; behavior is also verified in the deployed JS."""
import unittest
from html.parser import HTMLParser
from pathlib import Path

class Buttons(HTMLParser):
    def __init__(self):
        super().__init__();self.controls={}
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if a.get('id','').startswith('copy-'):self.controls[a['id']]=(tag,a)

class ClipboardDashboardTests(unittest.TestCase):
    def test_controls_and_accessible_fallback(self):
        source=Path(__file__).with_name('research_dashboard.html').read_text()
        p=Buttons();p.feed(source)
        for ident in ('copy-all','copy-top5','copy-top10'):
            tag,attrs=p.controls[ident]
            self.assertEqual(tag,'button');self.assertIn('disabled',attrs);self.assertEqual(attrs['type'],'button')
        self.assertEqual(p.controls['copy-status'][1]['aria-live'],'polite')
        self.assertIn('readonly',p.controls['copy-fallback'][1])
        self.assertIn('hidden',p.controls['copy-manual'][1])
        self.assertIn("copyTickers(latest.ranked,limit)",source)
        self.assertIn("copyList(Infinity)",source)
        self.assertIn("copyList(5)",source)
        self.assertIn("copyList(10)",source)
        self.assertIn("tickers.join(', ')",source)
        self.assertIn('partial scan; ranking may change',source)
        self.assertIn('BEGIN COPY HELPERS',source)
if __name__=='__main__':unittest.main()
