from pathlib import Path
import unittest,runpy,tempfile,hashlib
from unittest.mock import patch
from PIL import Image
import av
folder=Path(__file__).parent
v=runpy.run_path(str(folder/'consolidate.py'))
decode=runpy.run_path(str(folder/'decode.py'))['decode']

class Tests(unittest.TestCase):
    def test_dedup(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            a=base/'a'
            b=base/'b'
            Image.new('RGB',(48,32),'green').save(a,'PNG')
            b.write_bytes(a.read_bytes())
            original=a.read_bytes()
            def save(p):return v['archive'](p,len(original),p.stat().st_mtime_ns)
            with patch.dict(v['archive'].__globals__,out=base):
                h,ext=save(a)
                self.assertEqual((h,ext),save(b))
                self.assertEqual(h,hashlib.sha256(original).hexdigest())
                self.assertEqual(ext,'png')
                path=next((base/'objects').glob('*/*.png'))
                self.assertEqual(decode(path,'png'),('ok',1))
                self.assertEqual(len(list((base/'objects').glob('*/*'))),1)
                path.write_bytes(bytes(len(original)))
                with self.assertRaisesRegex(ValueError,'integrity'):save(a)
                self.assertEqual(a.read_bytes(),original)
                self.assertEqual(b.read_bytes(),original)
                with self.assertRaisesRegex(ValueError,'Source changed'):v['archive'](a,len(original),0)
    def test_movie(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'movie.mp4'
            with av.open(str(p),'w') as c:
                s=c.add_stream('mpeg4',rate=24)
                s.width=s.height=32
                for i in range(4):
                    for pkt in s.encode(av.VideoFrame.from_image(Image.new('RGB',(32,32),'blue'))):c.mux(pkt)
                for pkt in s.encode():c.mux(pkt)
            self.assertEqual(decode(p,'mp4'),('ok',4))
            p.write_bytes(b'invalid')
            with self.assertRaises(Exception):decode(p,'mp4')
            self.assertEqual(decode(p,'bin'),('unknown-format',0))

    def test_resume_and_readback(self):
        d=runpy.run_path(str(folder/'decode.py'))
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            (base/'Manifest.db').touch()
            stamp=(base/'Manifest.db').stat().st_mtime_ns
            src=base/'00'/'source'
            src.parent.mkdir()
            Image.new('RGB',(16,16),'red').save(src,'PNG')
            rows=[(('device',version,'key'),src,src.stat().st_size,src.stat().st_mtime_ns)
                  for version in ['a','b']]
            with (patch.dict(v['copy'].__globals__,out=base,reserve=0,listing=lambda *_:rows),
                  patch.dict(v['mod'],roots=lambda:[(base,stamp)]),
                  patch.dict(d['process'].__globals__,out=base),
                  patch.dict(d['v']['pause'].__globals__,out=base,reserve=0)):
                with v['closing'](v['db']()) as c:
                    v['copy'](c)
                    v['copy'](c)
                    d['process'](c,None,quiet=True)
                    self.assertEqual(c.execute('select count(*) from copies').fetchone()[0],2)
                    self.assertEqual(c.execute('select decode from objects').fetchall(),[('ok',)])
                    self.assertEqual(c.execute('pragma integrity_check').fetchone()[0],'ok')
if __name__=='__main__':unittest.main()
