import unittest
from engine import scan, aggregate, count_targets, Settings
def b(i,o,h,l,c,v=100): return (f'2026-01-{i:02d}',o,h,l,c,v)
prior=[b(i,16-i*.5,17-i*.5,15-i*.5,16-i*.5) for i in range(1,6)]
base=[b(i,12,13 if i%3 else 13.3,10 if i%3 else 10.2,12) for i in range(6,18)]
spring=b(18,11,12,9,10.5)
test=b(19,10.5,11,10,10.8,50)
class TestEngine(unittest.TestCase):
    def test_spring(self):
        r=scan(prior+base+[spring,test],'daily')
        self.assertEqual(r['setup'],'Spring and test')
        self.assertEqual(r['status'],'research_candidate')
        self.assertFalse(r['full_wyckoff_qualified'])
    def test_no_spring(self):
        r=scan(prior+base+[b(18,12,16.5,11,14.5,200),b(19,14,14,13.3,13.8,50)],'weekly')
        self.assertEqual(r['setup'],'SOS and LPS')
    def test_expiry_sticky(self):
        r=scan(prior+base+[spring,test,b(20,11,13,10.7,12),b(21,11,11.1,10.2,10.8)],'daily')
        self.assertEqual(r['status'],'expired')
        self.assertEqual(r['confirmation_date'],test[0])
    def test_daily_invalidates_weekly(self):
        r=scan(prior+base+[spring,test],'weekly',daily=[b(20,10,11,8,10)])
        self.assertEqual(r['status'],'invalidated')
    def test_missing(self):
        self.assertEqual(scan(prior+base+[spring,(*test[:5],None)],'monthly')['status'],'unavailable')
    def test_count(self):
        self.assertEqual(count_targets(23,100,3,10500,11300),[17400,17800,18200])
    def test_month_partial(self):
        r=[('2026-01-30',1,2,1,2,100),('2026-02-02',2,3,2,3,100)]
        following={'2026-01-30':'2026-02-02','2026-02-02':'2026-02-03'}
        self.assertEqual(aggregate(r,'monthly',[x[0] for x in r],following.__getitem__),[r[0]])
    def test_daily_duplicate(self):
        self.assertEqual(scan(prior+base+[spring,spring],'daily')['status'],'unavailable')
if __name__=='__main__': unittest.main()
