"""Archive worker for FileKit.Photos. Private, local SQLite telemetry and immutable storage."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import time, json, logging, hashlib, sqlite3, sys, threading, os, shutil, re, uuid, zipfile, itertools
import requests
from contextlib import closing
sql_lock=threading.Lock()
import runpy
src=runpy.run_path(str(Path(__file__).with_name('apple_source.py')))
cfg,root,state,key,atomic,require=[src[k] for k in ('cfg','root','state','key','atomic','require')]
now=time.monotonic
MiB=1048576
def load(p): return json.loads(p.read_text(encoding='utf-8-sig'))
def sha(path):
    with path.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
def record(path): return {'Size':path.stat().st_size,'Sha256':sha(path)}
def db():
    con=sqlite3.connect(root/'telemetry.sqlite',timeout=30)
    con.execute('CREATE TABLE IF NOT EXISTS events(at REAL,batch INTEGER,phase TEXT,item TEXT,seconds REAL,bytes INTEGER,status TEXT,workers INTEGER,delay REAL)')
    return con
def event(batch,phase,item,start,size,status,workers=1,delay=0):
    row=(time.time(),batch,phase,item,now()-start,size,status,workers,delay)
    with sql_lock:
        try:
            with closing(db()) as c, c:
                c.execute('INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?)',row)
        except sqlite3.OperationalError as exc:
            print('Telemetry fallback:',exc.sqlite_errorname,flush=True)
            with (root/'events-fallback.jsonl').open('a',encoding='utf8') as f:
                f.write(json.dumps(row)+chr(10))

class Governor:
    def __init__(self):
        self.lock=threading.Lock()
        self.maximum=cfg['workers']
        self.limit=min(3,self.maximum)
        self.pause=0
        self.good=0
    def wait(self):
        while True:
            wait=self.pause-now()
            if wait<=0: return
            time.sleep(min(5,wait))
    def adjust(self,retry,attempt=0,after=0):
        with self.lock:
            if retry:
                self.limit=max(1,self.limit//2)
                self.good=0
                delay=max(after,min(120,2**(attempt+1)))
                self.pause=max(self.pause,now()+delay)
                return delay
            self.good+=1
            if self.good>=20:
                self.limit=min(self.maximum,self.limit+1)
                self.good=0
            return 0
governor=Governor()
sessions=threading.local()
def media(task):
    batch,asset,role,meta,folder=task
    v=asset.versions[src['roles'][role]]
    require(key(v.checksum)==meta['source'] and v.size==meta['size'] and v.url.startswith('https://'),'Version mismatch')
    if not hasattr(sessions,'http'):
        sessions.http=requests.Session()
    ident=meta['source']
    for attempt in range(cfg['retries']+1):
        governor.wait()
        start=now()
        n=0
        after=0
        big=v.size>=64*MiB
        temp=root/(uuid.uuid4().hex+'.partial') if big else None
        buf=bytearray()
        digest=hashlib.sha256()
        try:
            def fetch(url,**kw):
                return sessions.http.get(url,timeout=(15,cfg['timeoutSeconds']),**kw)
            from types import SimpleNamespace
            with asset.download(SimpleNamespace(get=fetch),v.url) as response:
                if response.status_code not in (200,206):
                    status='http-'+str(response.status_code)
                    retry=response.status_code in (408,429,500,502,503,504)
                    value=response.headers.get('Retry-After','0')
                    after=int(value) if value.isdigit() else 0
                else:
                    out=temp.open('xb') if big else None
                    try:
                        for chunk in response.iter_content(512*1024):
                            n+=len(chunk)
                            require(n<=v.size,'Oversized transfer')
                            digest.update(chunk)
                            if big: out.write(chunk)
                            else: buf.extend(chunk)
                    finally:
                        if out: out.close()
                    if n==v.size:
                        governor.adjust(False)
                        event(batch,'download',ident,start,n,'ok',governor.limit)
                        return digest.hexdigest(),temp if big else buf
                    status='short-read'
                    retry=True
        except requests.RequestException as exc:
            status='timeout' if isinstance(exc,requests.Timeout) or 'timed out' in str(exc).lower() else type(exc).__name__
            retry=True
        delay=governor.adjust(True,attempt,after) if retry else 0
        event(batch,'download',ident,start,n,status,governor.limit,delay)
        if not retry or attempt==cfg['retries']: raise RuntimeError('Transfer stopped: '+status)
        print(f'{status} | backoff {delay}s | concurrency {governor.limit}',flush=True)

def pilot():
    folder=state/key(cfg['pilot'])[:16]
    proof=load(next(folder.glob('complete-*.json')))
    require(load(folder/'selection.json')['AccountId']==load(root/'selection.json')['account'],'Different pilot account')
    result={}
    for name,entry in proof['Files'].items():
        require(record(folder/name)==entry,'Changed pilot file')
        result[entry['Sha256']]={'path':cfg['pilot']+'/'+name,'member':None}
    return result

plan_batches=runpy.run_path(str(Path(__file__).with_name('batches.py')))['batches']
def batches(items):
    return plan_batches(items,cfg)

def xmp(asset,role,name):
    data=src['generate_xmp_file'](logging.getLogger(),str(root/name),asset._asset_record,False,src['roles'][role],write_content=lambda _:None)
    require(data,'XMP generation failed')
    src['ElementTree'].fromstring(data)
    return data

def prepare(batch,group,objects,seen):
    start=now()
    tag=f'part-{batch:03}'
    path=root/tag
    stage=root/(tag+'-'+uuid.uuid4().hex+'.pending')
    stage.mkdir()
    remote=cfg['destination']+'/'+tag+'/'
    name=tag+'.zip'
    catalog=[]
    def store(z,member,digest,payload):
        if digest in seen: return seen[digest]
        if isinstance(payload,Path):
            target=stage/Path(member).name
            require(not target.exists(),'Filename conflict')
            payload.rename(target)
            location={'path':remote+target.name,'member':None}
        else:
            z.writestr(member,payload)
            location={'path':remote+name,'member':member}
        seen[digest]=location
        return location
    with zipfile.ZipFile(stage/name,'x',compression=zipfile.ZIP_STORED,allowZip64=True) as z, ThreadPoolExecutor(max_workers=cfg['workers']) as pool:
        jobs=[]
        for a in group:
            catalog.append(dict(id=a['id'],filename=a['filename'],created=a['created'],video=a['video'],files={}))
            for role,meta in a['parts'].items():
                jobs.append((batch,objects[a['id']],role,meta,a['id'][:20],catalog[-1]))
        it=iter(jobs)
        while wave:=list(itertools.islice(it,governor.limit)):
            futures=[pool.submit(media,job[:5]) for job in wave]
            for job,f in zip(wave,futures):
                _,asset,role,meta,folder,entry=job
                h,content=f.result()
                member=folder+'/'+meta['name']
                entry['files'][role]=dict(**meta,sha256=h,**store(z,member,h,content))
                if role not in ('motion','editedMotion'):
                    data=xmp(asset,role,meta['name'])
                    h=hashlib.sha256(data).hexdigest()
                    entry['files'][role+'Xmp']=dict(name=meta['name']+'.xmp',size=len(data),sha256=h,**store(z,member+'.xmp',h,data))
            del futures,wave,content
        z.writestr('index.json',json.dumps(catalog,ensure_ascii=False,indent=1).encode())
    with zipfile.ZipFile(stage/name) as z:
        require(z.testzip() is None,'Archive CRC failed')
        require(len(z.namelist())==len(set(z.namelist())),'Member collision')
    files={p.name:record(p) for p in stage.iterdir()}
    marker=root/(tag+'.prepared.json')
    atomic(marker,dict(pending=stage.name,files=files,assets=catalog))
    stage.rename(path)
    marker.rename(root/(tag+'.json'))
    size=sum(f['Size'] for f in files.values())
    event(batch,'stage',tag,start,size,'ok',governor.limit)
    print(f'{tag} sealed | {len(group)} items | {size/1e6:.1f} MB | {governor.limit} workers | {now()-start:.1f}s',flush=True)

def run(limit):
    import msvcrt
    lock=(root/'stage.lock').open('a+b')
    deadline=now()+7200
    while True:
        try:
            lock.seek(0)
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            break
        except OSError:
            if os.getenv('FILEKIT_STAGE_AHEAD') or now()>deadline:raise
            if (root/'staged.json').exists():return
            time.sleep(3)
    if (root/'staged.json').exists():return
    require(1<=cfg['batchItems']<=100 and 1<=cfg['workers']<=8 and 0<cfg['maxBatchMiB']<=4096,'Unsafe batch settings')
    start=now()
    client,items,objects=src['select']()
    seen=pilot()
    groups=list(batches(items))
    event(0,'inventory','',start,0,'ok')
    print('Planned batches:',len(groups),flush=True)
    for i,group in enumerate(groups,1):
        tag=f'part-{i:03}'
        manifest=root/(tag+'.json')
        marker=root/(tag+'.prepared.json')
        if marker.exists() and not manifest.exists():
            ready=load(marker)
            require(re.fullmatch(tag+r'-[0-9a-f]{32}\.pending',ready['pending']),'Invalid stage marker')
            if not (root/tag).exists(): (root/ready['pending']).rename(root/tag)
            require({p.name:record(p) for p in (root/tag).iterdir()}==ready['files'],'Interrupted package mismatch')
            marker.rename(manifest)
        if manifest.exists():
            info=load(manifest)
            require([a['id'] for a in info['assets']]==[a['id'] for a in group],'Batch mismatch')
            require({p.name:record(p) for p in (root/tag).iterdir()}==info['files'],'Stage has changed')
            for a in info['assets']:
                for x in a['files'].values(): seen[x['sha256']]={'path':x['path'],'member':x['member']}
            continue
        require(shutil.disk_usage(root).free>cfg['reserveGiB']*1024**3+sum(m['size'] for a in group for m in a['parts'].values()),'Space reserve')
        prepare(i,group,objects,seen)
        if i==limit: return
    if not (root/'staged.json').exists(): atomic(root/'staged.json',{'batches':len(groups),'items':len(items)})

if __name__=='__main__':
    try: run(int(sys.argv[1]) if len(sys.argv)>1 else 0)
    except Exception as e:
        print(type(e).__name__,str(e) if type(e) in (ValueError,RuntimeError) else '',flush=True)
        import traceback
        print([(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(e.__traceback__)],flush=True)
        sys.exit(1)
