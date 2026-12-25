"""Offline fixtures. No user databases or network connections."""
import runpy,sqlite3,tempfile,unittest
from contextlib import closing
from pathlib import Path
a=runpy.run_path(str(Path(__file__).with_name('audit.py')))

class Tests(unittest.TestCase):
    def test_alternate_and_dates(self):
        guide=runpy.run_path(str(Path(__file__).with_name('dates.py')))
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'device'
            old=root.parent/'iMazing.Versions/Versions/device/2025-01-01'
            key=a['fid']('HomeDomain','Library/SMS/sms.db')
            for p in (root,old):
                (p/key[:2]).mkdir(parents=True)
                with closing(sqlite3.connect(p/key[:2]/key)) as c,c:
                    c.execute('create table attachment(guid,filename,total_bytes)')
                    c.execute("insert into attachment values('one',?,3)",('~/Library/SMS/Attachments/'+p.name,))
                    if p==root:
                        c.executescript('create table message(date,is_from_me);insert into message values(700000000000000000,0);create table message_attachment_join(message_id,attachment_id);insert into message_attachment_join values(1,1);create table chat_message_join(message_id,chat_id);insert into chat_message_join values(1,22);')
            h=a['fid']('MediaDomain','Library/SMS/Attachments/'+old.name)
            (old/h[:2]).mkdir(exist_ok=True)
            (old/h[:2]/h).write_bytes(b'abc')
            for size,status in [(3,'alternate'),(4,'possible')]:
                details={1:dict(size=size,status='no_path',kind='image')}
                dates=guide['locate'](a,root,details)
                row=guide['rows'](details,dates)[0]
                self.assertEqual(row[2:7],[22,0,'image',status,old.name])
                self.assertTrue(row[1].startswith('2023-03'))
    def test_current_and_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'device'
            root.mkdir()
            sms=a['fid']('HomeDomain','Library/SMS/sms.db')
            def write(folder,h,data):
                path=folder/h[:2]/h
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(data)
                return path
            names=['Library/SMS/Attachments/'+str(i)+'.jpg' for i in range(8)]
            ids=[a['fid']('MediaDomain',p) for p in names]
            with closing(sqlite3.connect(root/'Manifest.db')) as db,db:
                db.execute('create table Files(relativePath,fileID,domain,flags)')
                db.execute('create index FilesRelativePathIdx on Files(relativePath)')
                db.execute("insert into Files values('Library/SMS/sms.db',?,'HomeDomain',1)",(sms,))
                db.executemany("insert into Files values(?,?,'MediaDomain',1)",zip(names[:4],ids))
            write(root,ids[0],b'abc')
            write(root,ids[1],b'ab')
            write(root,ids[2],b'')
            with closing(sqlite3.connect(write(root,sms,b''))) as db,db:
                db.execute('create table attachment(filename,mime_type,total_bytes,is_sticker,hide_attachment,ck_record_id)')
                db.execute('create table message_attachment_join(attachment_id)')
                for i,path in enumerate(names):
                    db.execute("insert into attachment values(?,'image/jpeg',3,?,?,null)",('~/'+path,i==5,i==6))
                db.executemany('insert into message_attachment_join values(?)',[(i,) for i in [1,1,2,3,4,5,6,7]])
            result,targets=a['collect'](root)
            c=result['counts']['image']
            self.assertEqual(c['records'],5)
            for key in ['present_size_match','size_mismatch','missing_file','empty','absent_manifest']:
                self.assertEqual(c[key],1)
            self.assertEqual(result['other']['unlinked_image'],1)
            versions=root.parent/'iMazing.Versions/Versions/device'
            for d in ('2025-01-01','2025-01-02'):
                write(versions/d,ids[4],b'abc')
                write(versions/d,ids[3],b'ab')
            self.assertEqual(a['history'](root,targets)['candidate_matches'],{'image':1})
            self.assertEqual((root/ids[1][:2]/ids[1]).read_bytes(),b'ab')
    def test_type(self):
        self.assertEqual(a['category'](None,'x.MOV'),'video')
        self.assertEqual(a['category']('image/jpeg',None),'image')
        self.assertIsNone(a['category']('audio/mpeg','x.JPG'))
    def test_journal_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'sample.db'
            Path(str(p)+'-wal').touch()
            with self.assertRaises(ValueError):a['db'](p)

if __name__=='__main__':unittest.main()
