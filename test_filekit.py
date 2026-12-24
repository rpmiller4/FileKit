import hashlib, tempfile, unittest
from unittest.mock import patch
from pathlib import Path
import filekit as f

class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = self.root/"photos"
        self.source.mkdir()
        self.state = self.root/"state"
        self.state.mkdir()
        self.cfg = dict(source=str(self.source),destination="drive:Archive",transfers=2,estimated_upload_mbps=50)
        for k in ("image.HEIC","image.MOV",".sidecar.AAE","empty"):
            (self.source/k).write_bytes(k.encode() if k!="empty" else b"")
        self.remote = {}
        self.calls = []
        def fake(*args):
            if args[0]=="about":
                return {"free":999}
            return [{"Path":k,"Size":len(v),"Hashes":{"sha256":hashlib.sha256(v).hexdigest()}} for k,v in self.remote.items()]
        def copy(args,check):
            self.calls.append(args[1])
            if args[1]=="mkdir":
                return
            self.assertEqual(args[1],"copy")
            self.assertIn("--ignore-existing",args)
            self.assertIn("--immutable",args)
            for k in Path(args[args.index("--files-from-raw")+1]).read_text().splitlines():
                self.assertNotIn(k,self.remote)
                self.remote[k]=(self.source/k).read_bytes()
        for p in (patch.object(f,"cloud",fake),patch.object(f.subprocess,"check_output",return_value="drive: drive "),patch.object(f.subprocess,"run",copy)):
            p.start()
            self.addCleanup(p.stop)

    def execute(self,action="copy"):
        f.run(action,self.cfg,self.state)

    def test_plan_offline(self):
        self.execute("plan")
        self.assertEqual(self.calls,[])

    def test_roundtrip_resume(self):
        self.execute()
        self.execute()
        self.execute("verify")
        self.assertEqual(self.calls.count("copy"),1)
        self.assertEqual(len(self.remote),4)
        self.assertEqual(len(f.scan(self.source)),4)

    def test_collision(self):
        self.remote["image.MOV"]=b"bad"
        with self.assertRaises(ValueError):
            self.execute()
        self.assertNotIn("copy",self.calls)

    def test_missing(self):
        self.execute()
        del self.remote["empty"]
        with self.assertRaises(ValueError):
            self.execute("verify")

    def test_new_local_file(self):
        self.execute()
        (self.source/"added").touch()
        with self.assertRaises(ValueError):
            self.execute()

    def test_duplicate(self):
        row=dict(Path="one",Size=1)
        with self.assertRaises(ValueError):
            f.index([row,row])

    def test_bad_manifest(self):
        (self.source/"hashes").write_text("0"*64+"  empty")
        self.cfg.update(manifest="hashes",manifest_entries=1)
        with self.assertRaises(ValueError):
            self.execute()
        self.assertNotIn("copy",self.calls)
