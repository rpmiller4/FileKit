import runpy, unittest
from pathlib import Path
api=runpy.run_path(str(Path(__file__).with_name('drive_audit.py')))
month='2026-12'
start,end=api['month_bounds'](month)

def interval(a,b):
    return dict(start='2026-12-01T00:'+a+'Z',end='2026-12-01T00:'+b+'Z',
                qualifyingWebDowntimeConfirmed=True,evidenceReference='test')

def result(*rows,now=end,complete=True):
    contract=dict(month=month,workspaceDriveCovered=True,agreementReference='example',
                  utcBoundaryConfirmed=True,entireMonthReviewed=complete,intervals=rows)
    return api['assess'](month,contract,now)[-1]

class Audit(unittest.TestCase):
    def test_profile_history(self):
        import tempfile,sqlite3
        from contextlib import closing
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)/('a'*16)
            root.mkdir()
            with closing(sqlite3.connect(root/'telemetry.sqlite')) as db:
                db.execute('create table events(at,batch,phase,seconds,status,workers,delay)')
                db.executemany('insert into events values(?,1,?,1,?,1,0)',[
                    (start-10,'profile','dedicated'),(start,'listing','ok'),
                    (start+1,'profile','default'),(start+2,'copy','throttle')])
                db.commit()
            rows=list(api['attempts'](Path(folder),month,end))
            self.assertEqual([r[-1] for r in rows],['dedicated','default'])
    def test_unknown(self):
        self.assertIn('UNDETERMINED',api['assess'](month,None,end)[-1])
        self.assertIn('UNDETERMINED',result(now=start+10))
        self.assertIn('UNDETERMINED',result(complete=False))
    def test_threshold_and_overlap(self):
        self.assertIn('WITHIN',result(interval('00','34'),interval('10','44')))
        self.assertIn('BELOW',result(interval('00','34'),interval('10','45'),complete=False))
    def test_invalid(self):
        for change in [dict(evidenceReference=''),dict(qualifyingWebDowntimeConfirmed=False)]:
            with self.assertRaises(ValueError):result(interval('00','10')|change)
        with self.assertRaises(ValueError):result(interval('10','00'))
        with self.assertRaises(ValueError):result(interval('00','10'),now=start)
    def test_window(self):
        rows=[(t,'a',1,'copy','throttle',1,1,0) for t in (0,5,60)]
        rows.extend([(6,'a',1,'backoff','retry',0,1,2),(7,'a',1,'listing','ok',1,1,0)])
        report=api['summarize'](rows)
        self.assertIn('75.00%',report[0])
        self.assertIn('Peak 2 ',report[1])

if __name__=='__main__':unittest.main()
