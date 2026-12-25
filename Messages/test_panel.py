import unittest,runpy,shutil,os
from pathlib import Path
from unittest.mock import patch
api=runpy.run_path(str(Path(__file__).with_name('panel.py')))
class Panel(unittest.TestCase):
    def setUp(self):
        self.r=dict(total=100,size=1000,copies=50,moved=500,unique=40,stored=400,first=100,
                    good=10,review=0,decoded=100,errors=0,future=300,paused=False,last=200)
    def estimate(self,**change):
        return api['estimate'](dict(self.r,**change),200)
    def test_parallel_eta(self):
        self.assertEqual(self.estimate()[3:],(100,600,600))
        self.assertEqual(self.estimate(decoded=400,future=0)[-1],100)
    def test_no_fictitious_eta(self):
        for data in [dict(first=None),dict(paused=True),dict(errors=1),dict(last=-500),dict(decoded=0)]:
            self.assertIsNone(self.estimate(**data)[-1])
    def test_drain_and_review(self):
        self.assertEqual(self.estimate(copies=100,moved=1000,future=0)[3:],(0,300,300))
        r=self.estimate(copies=100,moved=1000,future=0,good=39,review=1,decoded=400)
        self.assertEqual((r[0],r[-1]),('Complete with flags',0))
    def test_missing_or_busy(self):
        with patch.object(Path,'exists',return_value=False):
            self.assertEqual(api['panel'](Path('missing'),None,None),([],[]))
        with patch.object(Path,'exists',return_value=True),patch.dict(api['panel'].__globals__,snapshot=unavailable):
            self.assertIn('Waiting',api['panel'](Path('missing'),None,None)[0][0])

def unavailable(_):raise OSError()
if __name__=='__main__':unittest.main()
