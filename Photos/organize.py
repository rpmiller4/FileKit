"""Additive year/month export from published snapshots, preferring verified local bytes."""
import calendar, contextlib, datetime, hashlib, json, os, re, runpy, shutil, sqlite3, sys, time, uuid, zipfile
from pathlib import Path
home=Path(__file__).resolve().parents[1]
b=runpy.run_path(str(home/'Photos/buffer.py'))
state,load,check,bucket,sha=(b[k] for k in ('state','load','check','bucket','sha'))
cfg=load(home/'organize.settings.json')
dest=cfg['destination']
base=load(home/'progressive.settings.json')['destination'].rsplit('/',1)[0]
cache=state/'by-date'
tree=cache/'files'
dbfile=cache/'organized.sqlite'

def primary_pressure():
    try:
        now=time.time()
        for path in state.glob('*/telemetry.sqlite'):
            if path.stat().st_mtime<now-900:continue
            with contextlib.closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=0.3)) as db:
                if db.execute("""select 1 from events where phase in ('limit','backoff')
                              and at+max(300,coalesce(delay,0))>=? limit 1""",(now,)).fetchone():return True
        return False
    except (OSError,sqlite3.Error):
        return True

pace=runpy.run_path(str(home/'Photos/organizer_pace.py'))['Pace'](cfg,cache/'pace.sqlite',primary_pressure)
def drive(*args):
    return pace.run(*args)

def relative(row):
    date=datetime.date.fromisoformat(row['captured'][:10])
    role=row['role']
    folder=f'{date.year:04}/{date.month:02} {calendar.month_name[date.month]}/'
    stem=re.sub(r'[^\w .()-]','_',Path(row['source_name']).stem).strip(' .')[:45] or 'Photo'
    stem+='_'+row['asset_key'][:12]
    suffix=Path(row['filename']).suffix
    if role.endswith('Xmp'):
        suffix=Path(row['filename'][:-4]).suffix+'.xmp'
        folder+='Metadata/'
        stem+='_'+role[:-3]
    elif role in ('edited','editedMotion','alternative'):
        folder+='Edits/'
        if role=='alternative':stem+='_alternate'
        if role=='editedMotion' and row['filename'].lower().endswith(('.jpg','.jpeg')):suffix='.mp4'
    else:check(role in ('original','motion'),'Unknown role')
    check(re.fullmatch(r'\.[a-zA-Z0-9]{1,12}(\.xmp)?',suffix),'Unsafe extension')
    return folder+stem+suffix

def inventory(run):
    marker=load(bucket(run)/'published.json')
    h=marker['sha256']
    check(re.fullmatch('[0-9a-f]{64}',h),'Invalid snapshot')
    snap=state/f'FileKit-{h}.sqlite'
    check(sha(snap)==h and marker['path']==base+'/Manifests/'+run.split('/')[-1]+'/'+snap.name,'Snapshot mismatch')
    with contextlib.closing(sqlite3.connect(snap.as_uri()+'?mode=ro',uri=True)) as c:
        c.row_factory=sqlite3.Row
        scan=c.execute('select items,verified from scans where run=?',(run,)).fetchone()
        rows=c.execute("""select i.run,i.asset_key,i.batch,i.captured,i.source_name,x.role,x.filename,x.drive_path,
            x.zip_member,x.sha256,p.bytes,o.sha256 package,o.bytes package_size from inventory i
            join components x using(run,asset_key) join payloads p on x.sha256=p.sha256 join objects o on x.drive_path=o.path
            where i.run=? and i.status='verified' and o.checked_utc is not null order by i.batch,i.position,x.role""",(run,)).fetchall()
    check(scan and scan[0]==scan[1]==sum(r['role']=='original' for r in rows)>0,'Incomplete snapshot')
    paths=set()
    for r in rows:
        rel=relative(r).casefold()
        check(rel not in paths and r['drive_path'].startswith((run+'/',base+'/Pilot-001/')),'Path conflict')
        paths.add(rel)
    return rows

def ensure_file(path,size,digest,write):
    path.parent.mkdir(parents=True,exist_ok=True)
    check(path.resolve().is_relative_to(cache.resolve()),'Unsafe cache path')
    if not path.exists():
        temp=cache/(uuid.uuid4().hex+'.partial')
        write(temp)
        check(temp.stat().st_size==size and sha(temp)==digest,'Downloaded checksum mismatch')
        temp.rename(path)
    else: check(path.stat().st_size==size and sha(path)==digest,'Existing local file mismatch')

def retained(r):
    # Follow the object's own part, which can precede the referencing batch.
    run=r['run']
    pilot=base+'/Pilot-001'
    check(re.fullmatch(re.escape(base)+r'/(Photos-[0-9]{3}|Archive-001)',run),'Unexpected archive')
    source=r['drive_path']
    owner=pilot if source.startswith(pilot+'/') else run
    check(source.startswith(owner+'/'),'Unexpected object owner')
    rel=source[len(owner)+1:]
    prefix='batch' if owner==pilot else 'part'
    check(re.fullmatch(prefix+r'-[0-9]{3}/[^:/\\]+',rel) and not rel.endswith(('.', ' ')),'Unsafe object path')
    root=bucket(owner)
    path=root/rel
    check(path.resolve().is_relative_to(root.resolve()),'Escaping archive path')
    try:
        b['safe'](root,True)
        b['safe'](path.parent,True)
        b['safe'](path)
    except FileNotFoundError:
        return None
    check(path.stat().st_size==r['package_size'] and sha(path)==r['package'],'Retained archive checksum mismatch')
    return path

def source_package(r):
    h=r['package']
    check(re.fullmatch('[0-9a-f]{64}',h),'Invalid package digest')
    path=retained(r)
    if path is not None:
        return path,'local archive'
    path=cache/'objects'/h
    origin='organizer cache' if path.exists() else 'Drive'
    if origin=='Drive':
        print('Fetching verified Drive source',r['drive_path'].split('/')[-2],flush=True)
    ensure_file(path,r['package_size'],h,lambda p:drive('copyto',r['drive_path'],p,'--immutable','--ignore-existing'))
    return path,origin

def extract(rows):
    with contextlib.ExitStack() as stack:
        unpack_group(rows,stack)

def unpack_group(rows,stack):
    archives={}
    packages={}
    for r in rows:
        key=r['package']
        if key not in packages:
            package,origin=source_package(r)
            packages[key]=package
            print('Source',origin,r['package_size'],'bytes verified',flush=True)
        package=packages[key]
        def unpack(temp):
            if r['zip_member']:
                if key not in archives:archives[key]=stack.enter_context(zipfile.ZipFile(package))
                z=archives[key]
                check(z.getinfo(r['zip_member']).file_size==r['bytes'],'Wrong member size')
                with z.open(r['zip_member']) as source,temp.open('xb') as out:shutil.copyfileobj(source,out)
            else:
                with package.open('rb') as source,temp.open('xb') as out:shutil.copyfileobj(source,out)
        ensure_file(tree/relative(r),r['bytes'],r['sha256'],unpack)


def compare(rows,expected,complete):
    seen=set()
    for row in rows:
        path=row['Path']
        check(path not in seen and path in expected and (row['Size'],row['Hashes'].get('sha256'))==expected[path],'Duplicate or conflicting Drive file')
        seen.add(path)
    if complete:check(seen==set(expected),'Missing Drive file')
    return len(seen)

def send(rows):
    expected={relative(r):(r['bytes'],r['sha256']) for r in rows}
    data=''.join(p+'\n' for p in sorted(expected)).encode()
    names=cache/(hashlib.sha256(data).hexdigest()+'.files')
    if not names.exists():names.write_bytes(data)
    check(names.read_bytes()==data,'File list changed')
    args=['--files-from-raw',str(names)]
    def listing():return json.loads(drive('lsjson',dest,'-R','--files-only','--hash','--hash-type','sha256',*args))
    if compare(listing(),expected,False)<len(rows):
        print('Uploading',len(rows),'individual files',flush=True)
        drive('copy',tree,dest,'--immutable','--ignore-existing',*args)
    compare(listing(),expected,True)
    print('Drive SHA-256 matched. Reading back',len(rows),'files',flush=True)
    drive('check',tree,dest,'--download','--one-way',*args)

schema="""create table if not exists organized(run text,asset_key text,role text,captured text,source_path text,
 member text,target text unique,sha256 text,bytes integer,checked_utc text,primary key(run,asset_key,role))"""
def publish(c,run):
    name=run.split('/')[-1]
    snap=cache/(name+'.sqlite')
    if not snap.exists():
        with contextlib.closing(sqlite3.connect(':memory:')) as out:
            out.execute(schema)
            with out:out.executemany('insert into organized values(?,?,?,?,?,?,?,?,?,?)',c.execute('select * from organized where run=?',(run,)))
            snap.write_bytes(out.serialize())
    folder=dest+'/_FileKit/Manifests'
    target=folder+'/'+name+'-'+sha(snap)+'.sqlite'
    drive('copyto',snap,target,'--immutable','--ignore-existing')
    check(drive('cat',target)==snap.read_bytes(),'Mapping snapshot mismatch')
    with c:c.execute('insert into published values(?,?)',(run,target))

def organize(c,run,rows):
    for tag in sorted({r['batch'] for r in rows}):
        group=[r for r in rows if r['batch']==tag]
        pending=[]
        for r in group:
            record=(run,r['asset_key'],r['role'],r['captured'],r['drive_path'],r['zip_member'],dest+'/'+relative(r),r['sha256'],r['bytes'])
            prior=c.execute('select * from organized where run=? and asset_key=? and role=?',record[:3]).fetchone()
            if prior:check(prior[:-1]==record,'Changed mapping')
            else:pending.append(record)
        if not pending:continue
        check(len(pending)==len(group),'Partial batch ledger')
        if (cache/'pause.txt').exists():return False
        check(shutil.disk_usage(cache).free>cfg['reserveGiB']*2**30+sum(r['bytes'] for r in group)+sum({r['package']:r['package_size'] for r in group}.values()),'Space reserve')
        print(run,tag,'starting',len(group),'files',flush=True)
        extract(group)
        print('Organizer rate',pace.workers,'transfers',pace.tps,'TPS',flush=True)
        send(group)
        with c:c.executemany("insert into organized values(?,?,?,?,?,?,?,?,?,datetime('now'))",pending)
        pace.batch_ok()
        print(run,tag,'readback verified',len(group),'files',flush=True)
    publish(c,run)
    return True

def main():
    import msvcrt
    check(dest==base.split(':')[0]+':Photos' and cfg['reserveGiB']>=50,'Check settings')
    tree.mkdir(parents=True,exist_ok=True)
    with (cache/'worker.lock').open('a+b') as lock,contextlib.closing(sqlite3.connect(dbfile,timeout=30)) as c:
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        if sys.stdout.isatty():
            # Keep a timed session log for console starts as well as redirected jobs.
            console=sys.stdout
            class Mirror:
                def __init__(self):
                    self.log=(state/time.strftime('organize-%Y%m%d%H%M%S.log')).open('x',encoding='utf8')
                def write(self,text):
                    self.log.write(text)
                    return console.write(text)
                def flush(self):
                    console.flush()
                    self.log.flush()
            sys.stdout=Mirror()
        c.execute(schema)
        c.execute('create table if not exists published(run text primary key,target text)')
        b['profile']()
        drive('mkdir',dest)
        while not (cache/'pause.txt').exists():
            runs=[base+f'/Photos-{i:03}' for i in range(1,1000)]+[base+'/Archive-001']
            run=next((r for r in runs if (bucket(r)/'published.json').exists() and not c.execute('select 1 from published where run=?',(r,)).fetchone()),None)
            if not run:break
            if not organize(c,run,inventory(run)):break
        print('Organizer paused or caught up',flush=True)

if __name__=='__main__':main()
