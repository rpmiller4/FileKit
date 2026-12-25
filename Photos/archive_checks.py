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
    def test_recover_only_proven_damage(self):
        import hashlib,zipfile
        api=runpy.run_path(str(source/'recover_part.py'))
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp)
            path=root/'part-001.zip'
            data=b'original clip bytes'
            with zipfile.ZipFile(path,'x') as z:z.writestr('clip.mov',data)
            good=api['record'](path)
            meta=dict(member='clip.mov',size=len(data),sha256=hashlib.sha256(data).hexdigest())
            part=dict(files={path.name:good},assets=[dict(id='one',files=dict(motion=meta))])
            path.write_bytes(path.read_bytes().replace(data,b'x'*len(data)))
            bad=api['record'](path)
            row=dict(Path=path.name,ID='obj',Size=bad['Size'],Hashes=dict(sha256=bad['Sha256']))
            compare=api['compare']
            self.assertEqual(compare([row],part['files'],[(path.name,bad)]),row)
            with self.assertRaises(ValueError):compare([row],part['files'],[])
            with self.assertRaises(ValueError):compare([row,row],part['files'],[(path.name,bad)])
            with self.assertRaises(ValueError):api['rebuild'](path,root/'wrong',part,lambda *_:b'changed')
            api['rebuild'](path,root/'fixed',part,lambda *_:data)
            self.assertEqual(api['record'](root/'fixed'),good)
            self.assertEqual(api['record'](path),bad)

    def test_organizer(self):
        api=runpy.run_path(str(source/'organize.py'))
        make=api['relative']
        row=dict(captured='2018-05-01T00:01:00+10:00',source_name='IMG_1000.HEIC',
                 role='original',filename='photo.HEIC',asset_key='1'*64)
        self.assertEqual(make(row),'2018/05 May/IMG_1000_111111111111.HEIC')
        self.assertEqual(make(dict(row,role='motion',filename='movie.MOV')),make(row)[:-4]+'MOV')
        self.assertNotEqual(make(row),make(dict(row,asset_key='2'*64)))
        self.assertIn('/Metadata/',make(dict(row,role='originalXmp',filename='photo.HEIC.xmp')))
        self.assertIn('/Edits/',make(dict(row,role='edited',filename='photo.JPG')))
        expected={'a':(3,'h')}
        item=dict(Path='a',Size=3,Hashes=dict(sha256='h'))
        self.assertEqual(api['compare']([item],expected,True),1)
        for bad in [[],[item,item],[dict(item,Size=2)],[dict(item,Hashes=dict(sha256='x'))]]:
            with self.assertRaises(ValueError):api['compare'](bad,expected,True)
        with self.assertRaises(ValueError):api['drive']('delete','irrelevant')

    def test_organizer_local_sources(self):
        import hashlib
        from unittest.mock import Mock
        api=runpy.run_path(str(source/'organize.py'))
        get=api['source_package']
        data=b'local package'
        digest=hashlib.sha256(data).hexdigest()
        run=api['base']+'/Photos-002'
        pilot=api['base']+'/Pilot-001'
        row=dict(run=run,batch='part-008',drive_path=run+'/part-003/part-003.zip',
                 package=digest,package_size=len(data))
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp)
            bucket=lambda name:root/name.split('/')[-1]
            path=bucket(run)/'part-003/part-003.zip'
            path.parent.mkdir(parents=True)
            path.write_bytes(data)
            media=bucket(pilot)/'batch-002/movie.MOV'
            media.parent.mkdir(parents=True)
            media.write_bytes(data)
            fetch=Mock(side_effect=lambda cmd,remote,local,*flags:local.write_bytes(data))
            with patch.dict(get.__globals__,cache=root/'cache',drive=fetch,bucket=bucket):
                self.assertEqual(get(row),(path,'local archive'))
                self.assertEqual(get(dict(row,drive_path=pilot+'/batch-002/movie.MOV')),(media,'local archive'))
                for bad in ['../other','part-001/../../out','part-003/other:stream']:
                    with self.assertRaises(ValueError):get(dict(row,drive_path=run+'/'+bad))
                path.write_bytes(b'X'+data[1:])
                with self.assertRaisesRegex(ValueError,'checksum mismatch'):get(row)
                fetch.assert_not_called()
                missing=dict(row,drive_path=run+'/part-004/part-004.zip')
                self.assertEqual(get(missing)[1],'Drive')
                self.assertEqual(get(missing)[1],'organizer cache')
                fetch.assert_called_once()
                with self.assertRaisesRegex(ValueError,'checksum mismatch'):get(row)

    def test_organizer_resume(self):
        import sqlite3
        from unittest.mock import Mock
        api=runpy.run_path(str(source/'organize.py'))
        work=api['organize']
        row=dict(captured='2018-01-01',source_name='IMG.HEIC',asset_key='a'*64,
                 role='original',filename='original.HEIC',drive_path='source',zip_member='one',
                 sha256='b'*64,batch='part-001',package='pkg',package_size=13,bytes=4)
        with tempfile.TemporaryDirectory() as tmp,closing(sqlite3.connect(':memory:')) as db:
            db.execute(api['schema'])
            send=Mock(side_effect=[RuntimeError('interrupted'),None])
            with patch.dict(work.__globals__,extract=Mock(),send=send,publish=Mock(),
                            cfg=dict(reserveGiB=0),cache=pathlib.Path(tmp)):
                with self.assertRaises(RuntimeError):work(db,'run',[row])
                self.assertEqual(db.execute('select count(*) from organized').fetchone()[0],0)
                work(db,'run',[row])
                work(db,'run',[row])
                self.assertEqual(send.call_count,2)
                self.assertEqual(db.execute('select count(*) from organized').fetchone()[0],1)
                with self.assertRaises(ValueError):work(db,'run',[dict(row,sha256='different')])

    def test_organizer_zip_reuse(self):
        import zipfile,hashlib
        extract=runpy.run_path(str(source/'organize.py'))['extract']
        with tempfile.TemporaryDirectory() as tmp:
            cache=pathlib.Path(tmp)
            path=cache/'sample.zip'
            rows=[]
            with zipfile.ZipFile(path,'x') as z:
                for name in ('a','b'):
                    z.writestr(name,name.encode())
                    rows.append(dict(package='one',package_size=1,zip_member=name,bytes=1,
                                     sha256=hashlib.sha256(name.encode()).hexdigest()))
            with patch.dict(extract.__globals__,cache=cache,tree=cache/'files',
                            relative=lambda r:r['zip_member'],source_package=lambda r:(path,'fixture')):
                with patch.object(zipfile,'ZipFile',wraps=zipfile.ZipFile) as opened:
                    extract(rows)
                    opened.assert_called_once()
                self.assertEqual((cache/'files'/'b').read_bytes(),b'b')
                with self.assertRaisesRegex(ValueError,'mismatch'):
                    extract([dict(rows[0],sha256='bad')])

    def test_organizer_yields(self):
        import sqlite3,time
        api=runpy.run_path(str(source/'organize.py'))
        guard=api['primary_pressure']
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp)
            (root/'folder').mkdir()
            with patch.dict(guard.__globals__,state=root),closing(sqlite3.connect(root/'folder/telemetry.sqlite')) as db:
                db.execute('create table events(phase,at,delay)')
                db.execute("insert into events values('limit',?,0)",(time.time()-400,))
                db.commit()
                self.assertFalse(guard())
                db.execute("insert into events values('backoff',?,30)",(time.time(),))
                db.commit()
                self.assertTrue(guard())
                pace=type(api['pace'])(api['cfg'],root/'test.sqlite',guard)
                with patch('subprocess.run',return_value=SimpleNamespace(returncode=0,stdout=b'',stderr=b'')) as proc:
                    pace.run('copy','source','target','--immutable','--ignore-existing')
                    cmd=proc.call_args.args[0]
                    self.assertEqual((pace.workers,pace.tps),(2,3))
                    self.assertEqual(cmd[cmd.index('--bwlimit')+1],'10M')

    def test_adaptive_organizer(self):
        import json,sqlite3
        from unittest.mock import Mock
        mod=runpy.run_path(str(source/'organizer_pace.py'))
        config=json.loads((source.parent/'organize.settings.json').read_text())
        config.update(transfers=4,transactionsPerSecond=6,cleanBatchesToIncrease=2)
        ok=SimpleNamespace(returncode=0,stdout=b'OK',stderr=b'')
        limit=SimpleNamespace(returncode=1,stdout=b'',stderr=b'HTTP 429 Too Many Requests Retry-After: 45')
        with tempfile.TemporaryDirectory() as tmp:
            path=pathlib.Path(tmp)/'pace.sqlite'
            pace=mod['Pace'](config,path)
            run=Mock(side_effect=[limit,ok])
            with patch.object(mod['subprocess'],'run',run),patch.object(mod['time'],'sleep') as sleep,patch.object(mod['time'],'time',return_value=1000):
                self.assertEqual(pace.run('check'),b'OK')
                self.assertGreater(sleep.call_args.args[0],44)
                self.assertEqual((pace.workers,pace.tps),(2,3))
                cmd=run.call_args.args[0]
                self.assertEqual(cmd[cmd.index('--checkers')+1],'2')
            pace.batch_ok()
            pace.batch_ok()
            self.assertEqual(2,pace.workers)
            pace.batch_ok()
            self.assertEqual((pace.workers,pace.tps),(3,4))
            for _ in range(30):pace.batch_ok()
            self.assertEqual((pace.workers,pace.tps),(8,8))
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute('select status from operations order by rowid').fetchall(),[('throttle',),('ok',)])
            recovered=SimpleNamespace(returncode=0,stdout=b'OK',stderr=b'Error 403 userRateLimitExceeded')
            with patch.object(mod['subprocess'],'run',return_value=recovered) as proc:
                self.assertEqual(pace.run('lsjson'),b'OK')
                self.assertEqual(proc.call_count,1)
                self.assertEqual((pace.workers,pace.tps),(4,4))
            self.assertEqual(mod['classify'](b'storageQuotaExceeded')[0],'access-or-quota')
            self.assertEqual(mod['classify'](b'i/o timeout')[0],'transient')
            with self.assertRaises(ValueError):pace.run('copy','a','b')

    def test_pipeline_time(self):
        import sqlite3
        api=runpy.run_path(str(source/'pipeline.py'))
        self.assertEqual(api['union']([(2,8),(1,6),(10,11),(3,4)]),8)
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('create table events(phase,at,seconds,bytes,status)')
            db.executemany('insert into events values(?,?,?,?,?)',[
                ('download',10,5,1000000,'ok'),('download',13,6,2000000,'ok'),
                ('copy',18,2,3000000,'ok'),('download',14,1,0,'http-429')])
            totals=api['summarize'](db)
            self.assertEqual((totals['download'],totals['sourceMB'],totals['apple429']),(9,3,1))
            self.assertEqual(totals['copy'],2)

    def test_staging_metrics(self):
        import sqlite3
        api=runpy.run_path(str(source/'pipeline.py'))
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('create table events(batch,phase,at,seconds,bytes,status,workers)')
            db.executemany('insert into events values(?,?,?,?,?,?,?)',[
                (1,'download',10,5,1000000,'ok',4),(1,'download',13,6,2000000,'ok',5),
                (1,'stage',15,11,3000000,'ok',1),(2,'download',20,4,4000000,'ok',8)])
            t=api['staging'](db)
            self.assertEqual((t['download'],t['sourceMB'],t['stage'],t['peak'],t['parts']),(8,3,11,5,1))

    def test_date_rates(self):
        rates=runpy.run_path(str(source/'dashboard.py'))['rates']
        self.assertIsNone(rates([],100))
        self.assertIsNone(rates([(90,100,1)],100))
        self.assertEqual(rates([(160,30,60000000),(70,100,1)],100),(30,1,1))
        recent=[(i*60,120,30000000) for i in range(8,1,-1)]
        self.assertEqual(rates(recent,1),(120,.5,5))
        self.assertEqual(rates(recent,0),(120,.5,5))

    def test_stage_lead(self):
        api=runpy.run_path(str(source/'dashboard.py'))
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp)
            (root/'part-001.json').write_text('{}')
            record=dict(assets=[{},{}],files={'part-001.zip':dict(Size=500000000)})
            with patch.dict(api['lead'].__globals__,busy=lambda path:True):
                msg=api['lead'](root,root,4,8,500000000,lambda _:record)
            self.assertIn('10 items / 1.00 GB',msg)
            self.assertIn('8 here + 2 in Photos-005',msg)

    def test_console_stop_reason(self):
        reason=runpy.run_path(str(source/'progress.py'))['stop_reason']
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp)
            log=root/'queue.log'
            log.with_suffix('.err').write_text('invalid_grant')
            self.assertIn('Drive sign-in expired',reason(root,log))
            (root/'audit-1.json').write_text('{"review":[[912,"editedMotion","private.jpg"]]}')
            msg=reason(root,log)
            self.assertIn('Item 912 / editedMotion',msg)
            self.assertNotIn('private.jpg',msg)

    def test_shared_still_before_live(self):
        hashes=runpy.run_path(str(source/'audit.py'))['pairing_hashes']
        still=dict(sha256='shared')
        first=dict(assets=[dict(files=dict(edited=still,original=dict(sha256='other')))])
        later=dict(assets=[dict(files=dict(edited=still,editedMotion=dict(sha256='movie'),
                                           editedXmp=dict(sha256='sidecar')))])
        for parts in ([first,later],[later,first]):
            self.assertEqual(hashes(iter(parts)),{'shared','movie'})

    def test_unpaired_rendition_guard(self):
        candidate=runpy.run_path(str(source/'audit.py'))['rendition_candidate']
        refs={k:dict(sha256=k) for k in ('original','motion','edited','editedMotion')}
        refs['edited']['format']='public.jpeg'
        refs['editedMotion']['format']='public.mpeg-4'
        ids={k:{'same'} for k in refs}
        ids['editedMotion']=set()
        self.assertTrue(candidate(refs,ids))
        for role in refs:
            self.assertFalse(candidate(refs,dict(ids,**{role:{'different'}})))
        self.assertFalse(candidate(refs,dict(ids,original=set())))
        refs['editedMotion']['format']='com.apple.quicktime-movie'
        self.assertFalse(candidate(refs,ids))
        bounce=runpy.run_path(str(source/'audit.py'))['bounce_candidate']
        self.assertFalse(bounce(refs,ids))
        self.assertTrue(bounce(refs,dict(ids,edited=set())))
        self.assertFalse(bounce(refs,dict(ids,edited=set(),motion={'other'})))

    def test_bounce_motion(self):
        import subprocess
        code="""import runpy
check=runpy.run_path('Photos/check_rendition.py')['bounce_frames']
frames=[bytes([i,150+i]*32) for i in range(7)]
loop=frames+frames[-2:0:-1]
check(frames[0],frames,loop)
for original,edit in [(frames,loop[:-1]),(frames,frames*2),(frames,frames[:1]*12),([bytes(64)],loop)]:
    try:check(frames[0],original,edit)
    except ValueError:continue
    raise AssertionError('Accepted invalid sequence')
"""
        subprocess.run([str(source.parent/'.tools/restore/Scripts/python.exe'),'-I','-c',code],
                       cwd=source.parent,check=True)

    def test_photo_priority_resume_and_tail(self):
        import sqlite3,json
        api=runpy.run_path(str(source/'apple_source.py'))
        key=api['key']
        class Album:
            offset=0
            def __len__(self):return len(rows)
            def __iter__(self):return iter(rows[self.offset:])
        rows=[SimpleNamespace(id=str(i),item_type=None,_asset_record={'recordName':str(i)}) for i in range(205)]
        rows[199].id=rows[198].id
        asset_id=lambda i:api['asset_key'](rows[int(i)])
        rows[202].item_type=api['AssetItemType'].MOVIE
        def describe(x):
            return dict(id=key(x.id),created=str(2020-int(x.id)//100)+'-01-02',
                        parts=dict(original=dict(size=int(x.id)+1)))
        client=SimpleNamespace(photos=SimpleNamespace(all=Album()))
        with tempfile.TemporaryDirectory() as tmp:
            state=pathlib.Path(tmp)
            with closing(sqlite3.connect(state/'library.sqlite')) as db:
                db.execute('CREATE TABLE inventory(account_key,asset_key,status,run)')
                db.execute('INSERT INTO inventory VALUES(?,?,?,?)',('user',key('201'),'verified','prior'))
                db.commit()
                seen=set()
                for i in range(1,5):
                    run=f'x:FileKit-Photos/Photos-{i:03}'
                    root=state/key(run)[:16]
                    root.mkdir()
                    cfg=dict(destination=run,items=60,window=100)
                    with patch.dict(api['older'].__globals__,state=state,root=root,cfg=cfg,describe=describe):
                        items=api['older'](client,'user',None)[1]
                        if i==1:self.assertEqual([x['id'] for x in items[:3]],list(map(asset_id,['200','203','204'])))
                        plan=json.loads((root/'selection.json').read_text())
                        if i==2:self.assertGreaterEqual(plan['resumeDepth'],100)
                        self.assertEqual(items,api['older'](client,'user',plan)[1])
                    self.assertFalse(seen.intersection(x['id'] for x in items))
                    seen.update(x['id'] for x in items)
                    if i==1:
                        import os
                        (root/'staged.json').write_text('{}')
                        ahead=state/'early'
                        ahead.mkdir()
                        with patch.dict(api['older'].__globals__,state=state,root=ahead,
                                        cfg=dict(cfg,destination='x:FileKit-Photos/Photos-002'),describe=describe):
                            with self.assertRaises(ValueError):api['older'](client,'user',None)
                            with patch.dict(os.environ,FILEKIT_STAGE_AHEAD='2'):
                                reserved=api['older'](client,'user',None)[1]
                                self.assertFalse(seen.intersection(x['id'] for x in reserved))
                    if i==2:self.assertEqual(reserved,items)
                    db.executemany('INSERT INTO inventory VALUES(?,?,?,?)',[('user',x['id'],'verified',run) for x in items])
                    db.commit()
                    (root/'published.json').write_text('{}')
                self.assertEqual(seen,{asset_id(i) for i in range(205) if i not in (201,202)})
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
        self.assertEqual(g.limit,2)
        for _ in range(200):g.adjust(False)
        self.assertEqual(g.limit,2)
        g.pause=0
        for _ in range(400):g.adjust(False)
        self.assertEqual(g.limit,g.maximum)
    def test_no_repeat_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            path=pathlib.Path(directory)/'one.json'
            m['atomic'](path,{'id':1})
            with self.assertRaises(FileExistsError):m['atomic'](path,{'id':2})
            self.assertEqual(m['load'](path),{'id':1})
    def test_concurrent_event_stress(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(globals_,root=pathlib.Path(temp)):
            def log(i):m['event'](1,'download',str(i),m['now'](),10,'ok')
            with ThreadPoolExecutor(8) as pool:list(pool.map(log,range(1199)))
            m['event'](1,'seal','done',m['now'](),0,'ok')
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
        clock=[1000]
        def advance(timeout):clock[0]+=timeout
        with patch.dict(globals_,event=log,governor=g,now=lambda:clock[0]),patch.object(g.lock,'wait',side_effect=advance):
            _,payload=m['media']((1,asset,'original',meta,'folder'))
            self.assertEqual((clock[0],g.active),(1019,0))
            self.assertEqual(payload,b'bytes')
            self.assertEqual([c.args[5] for c in log.call_args_list],['http-429','timeout','ok'])
            self.assertEqual(g.limit,1)
    def test_parallel_archive(self):
        import zipfile,hashlib,json
        from threading import Event
        signal=Event()
        group=[dict(id=str(i),filename=str(i),created='2020',video=False,
                    parts={'original':dict(size=4,name=str(i)+'.jpg')}) for i in range(24)]
        def component(job):
            if job[1]==0:self.assertTrue(signal.wait(4))
            if job[1]==5:signal.set()
            return hashlib.sha256(b'data').hexdigest(),b'data',b'<x/>'
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp)
            with patch.dict(globals_,root=root,component=component):
                m['prepare'](1,group,{str(i):i for i in range(24)},{})
                with zipfile.ZipFile(root/'part-001/part-001.zip') as z:
                    rows=json.loads(z.read('index.json'))
                    self.assertEqual([r['id'] for r in rows],[str(i) for i in range(24)])
                    self.assertEqual(len(z.namelist()),3)
                    self.assertTrue(all(r['files']['original']['member']=='0/0.jpg' for r in rows))
                with patch.dict(globals_,validate_zip=lambda _:m['require'](False,'CRC failure')):
                    with self.assertRaisesRegex(ValueError,'CRC failure'):
                        m['prepare'](2,group,{str(i):i for i in range(24)},{})
                self.assertFalse((root/'part-002.json').exists())
                self.assertFalse((root/'part-002').exists())

    def test_bounded(self):
        items=[{'parts':{'original':{'size':1000}}} for _ in range(1000)]
        groups=list(m['batches'](items))
        self.assertEqual(sum(map(len,groups)),1000)
        self.assertTrue(all(1<=len(g)<=m['cfg']['batchItems'] for g in groups))
if __name__=='__main__':unittest.main()
