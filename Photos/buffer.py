"""Release only sealed FileKit packages after publication. Preview by default."""
import argparse, contextlib, hashlib, json, os, re, runpy, sqlite3, stat, subprocess, sys, time, uuid
from pathlib import Path

home = Path(__file__).resolve().parents[1]
m = runpy.run_path(str(home/'Photos/manifest.py'))
state, load, check, cloud, bucket = (m[k] for k in ('state','load','check','cloud','bucket'))

def profile():
    if (state/'drive-profile.local.json').exists():
        subprocess.run([sys.executable,'-I',str(home/'Photos/check_drive_profile.py'),'--local'],check=True)
        os.environ['RCLONE_CONFIG'] = str(state/'oauth-filekit/rclone.conf')

def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def safe(path, directory=False):
    s=path.lstat()
    check(not (getattr(s,'st_file_attributes',0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
          and (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode) and s.st_nlink==1),
          'Unsafe buffer path or link')
    return s

def receipt(root,run):
    plan=load(root/'selection.json')
    check(plan['settings']['destination']==run,'Wrong volume')
    parts=sorted(root.glob('part-???.json'))
    assets=[]
    expected={}
    for i,p in enumerate(parts,1):
        tag=f'part-{i:03}'
        check(p.stem==tag,'Unexpected part')
        part=load(p)
        check(load(root/(tag+'.checked.json'))['Files']==part['files'],'Missing readback proof')
        assets.extend(part['assets'])
        for name,row in part['files'].items():
            check(Path(name).name==name and not re.search(r'[:/\\\x00-\x1f]',name)
                  and (name==tag+'.zip' or any(
                    x['path']==run+'/'+tag+'/'+name and not x['member'] and x['sha256']==row['Sha256']
                    for a in part['assets'] for x in a['files'].values())), 'Unexpected package name')
            expected[tag+'/'+name]=row
    audit=load(max(root.glob('audit-*.json')))
    check(expected and assets==audit['assets'] and not audit['review'] and
          [a['id'] for a in assets]==[a['id'] for a in plan['assets']], 'Audit incomplete')
    check(load(max(root.glob('complete-*.json')))['Files']==expected,'Final receipt mismatch')
    return expected,len(assets)

def listing(dest):
    rows=json.loads(cloud('lsjson',dest,'-R','--files-only','--hash','--hash-type','sha256'))
    check(len({r['Path'].casefold() for r in rows})==len(rows),'Duplicate Drive path')
    return {r['Path']:dict(Size=r['Size'],Sha256=r['Hashes']['sha256']) for r in rows}

def verify(run,root,expected,n):
    marker=load(root/'published.json')
    h=marker['sha256']
    check(re.fullmatch('[0-9a-f]{64}',h),'Invalid snapshot hash')
    snap=state/f'FileKit-{h}.sqlite'
    folder=run.split('/')[0]+'/Manifests/'+run.split('/')[-1]
    check(marker['path']==folder+'/'+snap.name and sha(snap)==h,'Snapshot mismatch')
    for db in (state/'library.sqlite',snap):
        with contextlib.closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=30)) as c:
            m['health'](c)
            check(c.execute('SELECT items,verified FROM scans WHERE run=?',(run,)).fetchone()==(n,n),'Incomplete SQLite scan')
            rows=c.execute('SELECT path,bytes,sha256 FROM objects WHERE instr(path,?)=1 AND checked_utc IS NOT NULL',(run+'/',))
            check({p[len(run)+1:]:dict(Size=b,Sha256=s) for p,b,s in rows}==expected,'SQLite package mismatch')
    profile()
    check(any(r.split()[:2]==[run.split(':')[0]+':','drive'] for r in cloud('listremotes','--long').decode().splitlines()),'Expected Google Drive')
    check(listing(folder).get(snap.name)==dict(Size=snap.stat().st_size,Sha256=h),'Drive manifest mismatch')
    check(listing(run)==expected,'Drive archive mismatch')
    pilot=load(root/'selection.json')['settings']['pilot']
    check(re.fullmatch(r'[\w-]+:FileKit-Photos/Pilot-001',pilot) and listing(pilot)==load(max(bucket(pilot).glob('complete-*.json')))['Files'],'Pilot mismatch')
    return h

def write(path,data):
    tmp=path.with_suffix('.'+uuid.uuid4().hex+'.tmp')
    with tmp.open('x') as f:
        json.dump(data,f)
        f.flush()
        os.fsync(f.fileno())
    tmp.rename(path)

def release(root,expected,h,apply):
    journal=root/'release-started.json'
    proof=dict(snapshot=h,inventory=m['digest'](json.dumps(expected,sort_keys=True).encode()))
    resumed=journal.exists()
    if resumed: check(load(journal)==proof,'Release journal mismatch')
    targets=[]
    for rel,row in expected.items():
        path=root/rel
        safe(path.parent,True)
        try: s=safe(path)
        except FileNotFoundError:
            if resumed: continue
            raise
        check(s.st_size==row['Size'] and sha(path)==row['Sha256'],'Local package mismatch')
        targets.append((path,s))
    total=sum(s.st_size for _,s in targets)
    print('Release' if apply else 'Preview',len(targets),'local packages',total,'bytes',flush=True)
    if apply:
        if not resumed: write(journal,proof)
        for path,s in targets:
            safe(path.parent,True)
            now=safe(path)
            check(os.path.samestat(now,s) and now.st_mtime_ns==s.st_mtime_ns and now.st_size==s.st_size,'Package changed')
            path.unlink()
        write(root/'released.json',dict(**proof,completed=time.time(),bytes=sum(x['Size'] for x in expected.values())))

def readback(run,expected):
    # Bound memory even for a multi-gigabyte standalone movie.
    for rel,row in expected.items():
        with subprocess.Popen(['rclone','cat',run+'/'+rel,'--timeout','90s','--retries','1'],
                              stdout=subprocess.PIPE) as proc:
            with proc.stdout as stream:
                digest=hashlib.file_digest(stream,'sha256').hexdigest()
            check(proc.wait()==0 and digest==row['Sha256'],'Drive readback failed')
    print('Drive bytes verified against audited receipts',len(expected),'packages')

def process(run,apply=False,download=False):
    check(re.fullmatch(r'[\w-]+:FileKit-Photos/(Archive-001|Photos-[0-9]{3})',run),'Invalid volume')
    root=bucket(run)
    for folder in (home/'state',state,root): safe(folder,True)
    print(run,flush=True)
    if not download and (root/'released.json').exists():
        print('Already released')
        return
    with (root/'drive.lock').open('a+b') as guard:
        if sys.platform=='win32':
            import msvcrt
            guard.seek(0)
            msvcrt.locking(guard.fileno(),msvcrt.LK_NBLCK,1)
        expected,n=receipt(root,run)
        h=verify(run,root,expected,n)
        if download: readback(run,expected)
        else: release(root,expected,h,apply)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--apply',action='store_true')
    mode.add_argument('--readback',action='store_true')
    parser.add_argument('volumes',nargs='+',help='Archive-001 or Photos-NNN')
    args=parser.parse_args()
    prefix=load(home/'progressive.settings.json')['destination'].rsplit('/',1)[0]
    for name in args.volumes: process(prefix+'/'+name,args.apply,args.readback)
