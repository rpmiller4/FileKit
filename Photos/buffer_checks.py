import hashlib, json, runpy, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

b=runpy.run_path(str(Path(__file__).with_name('buffer.py')))
release=b['release']

class Tests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.part=self.root/'part-001'
        self.part.mkdir()
        self.files={}
        for name in ['part-001.zip','movie.MOV']:
            (self.part/name).write_bytes(b'abc')
            self.files['part-001/'+name]=dict(Size=3,Sha256=hashlib.sha256(b'abc').hexdigest())
        self.keep=self.part/'other'
        self.keep.write_bytes(b'keep')
    def test_preview(self):
        release(self.root,self.files,'hash',False)
        self.assertEqual(len(list(self.part.iterdir())),3)
        self.assertFalse((self.root/'release-started.json').exists())
    def test_changed(self):
        (self.part/'movie.MOV').write_bytes(b'xyz')
        with self.assertRaises(ValueError):release(self.root,self.files,'hash',True)
        self.assertTrue((self.part/'part-001.zip').exists())
    def test_hardlink(self):
        (self.root/'other').hardlink_to(self.part/'movie.MOV')
        with self.assertRaises(ValueError):release(self.root,self.files,'hash',True)
    def test_resume(self):
        original=Path.unlink
        def stop(p):
            if p.name=='movie.MOV': raise PermissionError()
            original(p)
        with patch.object(Path,'unlink',stop),self.assertRaises(PermissionError):
            release(self.root,self.files,'hash',True)
        with self.assertRaises(ValueError):release(self.root,self.files,'different',True)
        release(self.root,self.files,'hash',True)
        self.assertTrue((self.root/'released.json').exists())
        self.assertEqual(list(self.part.iterdir()),[self.keep])
    def test_remote_mismatch_keeps_all(self):
        run='gdrive:FileKit-Photos/Photos-001'
        home=self.root/'fixture'
        state=home/'state/photos'
        root=state/'example'
        root.mkdir(parents=True)
        with patch.dict(b['process'].__globals__,home=home,state=state,bucket=lambda _:root,
                        receipt=lambda *_:(self.files,1),verify=lambda *_:b['check'](False,'Drive archive mismatch')):
            with self.assertRaisesRegex(ValueError,'Drive archive mismatch'):b['process'](run,True)
        self.assertFalse((root/'release-started.json').exists())
    def test_duplicate(self):
        with patch.dict(b['listing'].__globals__,cloud=lambda *args:json.dumps([dict(Path='a'),dict(Path='A')])):
            with self.assertRaises(ValueError):b['listing']('test')
if __name__=='__main__':unittest.main()
