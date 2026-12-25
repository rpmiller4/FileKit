"""Offline fault injection. No Apple or Google requests."""
import unittest, tempfile, runpy, pathlib, logging
from unittest.mock import patch
from types import SimpleNamespace
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor

source=pathlib.Path(__file__).parent
m=runpy.run_path(str(source/'stage.py'))
globals_=m['event'].__globals__
class Tests(unittest.TestCase):
    def test_manifest_resume(self):
        import sqlite3,json
        api=runpy.run_path(str(source/'manifest.py'))
        with tempfile.TemporaryDirectory() as temp, closing(sqlite3.connect(':memory:')) as db:
            root=pathlib.Path(temp)
            api['inventory'].__globals__['state']=root
            db.executescript(api['schema'])
            cfg=dict(destination='test:FileKit-Photos/New',pilot='test:FileKit-Photos/Old')
            pilot=api['bucket'](cfg['pilot'])
            pilot.mkdir()
            (pilot/'complete-1.json').write_text('{"Files":{}}')
            item=dict(id='asset',created='2026-01-01',filename='test.jpg',video=False,parts={})
            (root/'selection.json').write_text(json.dumps(dict(assets=[item],account='test',settings=cfg)))
            files={'test.jpg':dict(Size=20,Sha256='a'*64)}
            entry=dict(size=20,sha256='a'*64,name='test.jpg',member=None,
                       path=cfg['destination']+'/part-001/test.jpg')
            (root/'part-001.json').write_text(json.dumps(dict(files=files,assets=[dict(item,files=dict(original=entry))])))
            self.assertFalse(api['inventory'](db,root,cfg))
            receipt=root/'part-001.checked.json'
            receipt.write_text(json.dumps(dict(Files=files,CheckedUtc='2026-01-02')))
            for _ in range(2):
                self.assertTrue(api['inventory'](db,root,cfg))
                api['health'](db)
                for table in ('components','inventory','receipts','assets','payloads','objects'):
                    self.assertEqual(db.execute('SELECT count(*) FROM '+table).fetchone(),(1,))
            receipt.write_text('{"Files":{}}')
            with self.assertRaisesRegex(ValueError,'Receipt mismatch'):
                api['inventory'](db,root,cfg)
    def test_governor(self):
        g=m['Governor']()
        self.assertEqual(g.adjust(True,1,9),9)
        self.assertEqual(g.limit,1)
        for _ in range(200):g.adjust(False)
        self.assertEqual(g.limit,m['cfg']['workers'])
    def test_no_repeat_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            path=pathlib.Path(directory)/'one.json'
            m['atomic'](path,{'id':1})
            with self.assertRaises(FileExistsError):m['atomic'](path,{'id':2})
            self.assertEqual(m['load'](path),{'id':1})
    def test_concurrent_event_stress(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(globals_,root=pathlib.Path(temp)):
            def log(i):m['event'](1,'fixture',str(i),m['now'](),10,'ok')
            with ThreadPoolExecutor(4) as pool:list(pool.map(log,range(1200)))
            with closing(m['db']()) as db:
                self.assertEqual(db.execute('select count(distinct item) from events').fetchone()[0],1200)
                self.assertEqual(db.execute('pragma integrity_check').fetchone()[0],'ok')
    def test_timeout_and_throttle(self):
        import requests
        from unittest.mock import MagicMock
        blocked=MagicMock(status_code=429,headers={'Retry-After':'10'})
        ok=MagicMock(status_code=200)
        ok.iter_content.return_value=[b'bytes']
        for r in [ok,blocked]:r.__enter__.return_value=r
        meta=dict(source=m['key']('id'),size=5)
        asset=MagicMock()
        asset.versions={m['src']['roles']['original']:SimpleNamespace(size=5,checksum='id',url='https://example.invalid/image')}
        asset.download.side_effect=[blocked,requests.Timeout(),ok]
        g=m['Governor']()
        log=MagicMock()
        with patch.dict(globals_,event=log,governor=g),patch.object(g,'wait'):
            _,payload=m['media']((1,asset,'original',meta,'folder'))
            self.assertEqual(payload,b'bytes')
            self.assertEqual([c.args[5] for c in log.call_args_list],['http-429','timeout','ok'])
            self.assertEqual(g.limit,1)
    def test_bounded(self):
        items=[{'parts':{'original':{'size':1000}}} for _ in range(1000)]
        groups=list(m['batches'](items))
        self.assertEqual(sum(map(len,groups)),1000)
        self.assertTrue(all(1<=len(g)<=m['cfg']['batchItems'] for g in groups))
if __name__=='__main__':unittest.main()
