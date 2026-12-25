"""Single-worker, append-only local media consolidation. No cloud operations."""
from pathlib import Path
import subprocess,sqlite3,hashlib,os,sys,runpy,time,uuid,shutil,json,ctypes,datetime
from contextlib import closing
mod=runpy.run_path(str(Path(__file__).with_name('inventory.py')))
out,check,safe=mod['out'],mod['check'],mod['safe']
settings=json.loads((mod['home']/'messages.settings.json').read_text(encoding='utf-8-sig'))
reserve=settings['reserveGiB']*2**30
check(reserve>=150*2**30,'Invalid space reserve')
def low():
    if os.name=='nt':
        check(ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1),64),'Idle priority unavailable')

def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def pause():
    if (out/'pause.txt').exists():raise SystemExit('Paused at a file boundary')
    check(shutil.disk_usage(out).free>reserve,'Space reserve reached')

def identify(src):
    with src.open('rb') as f:data=f.read(32)
    if data.startswith(b'\xff\xd8\xff'):return 'jpg'
    if data.startswith(b'\x89PNG\r\n\x1a\n'):return 'png'
    if data.startswith((b'GIF87a',b'GIF89a')):return 'gif'
    if data[8:12]==b'WEBP':return 'webp'
    if data[4:8]==b'ftyp':
        brand=data[8:12]
        if brand in (b'heic',b'heix',b'hevc',b'hevx',b'mif1',b'msf1'):return 'heic'
        if brand in (b'avif',b'avis'):return 'avif'
        if brand.startswith(b'3g'):return '3gp'
        return 'mov' if brand==b'qt  ' else 'mp4'
    if data[:4] in (b'II*\x00',b'MM\x00*'):return 'tif'
    return 'bin'

def archive(src,size,mtime):
    def unchanged():
        st=safe(src)
        check((st.st_size,st.st_mtime_ns)==(size,mtime),'Source changed')
    unchanged()
    check(size>0,'Empty source')
    h=digest(src)
    ext=identify(src)
    unchanged()
    folder=out/'objects'/h[:2]
    folder.mkdir(parents=True,exist_ok=True)
    check(folder.resolve().is_relative_to(out.resolve()),'Unsafe destination')
    path=folder/(h+'.'+ext)
    if not path.exists():
        check(shutil.disk_usage(out).free>reserve+size,'Space reserve')
        temp=folder/(uuid.uuid4().hex+'.partial')
        with src.open('rb') as f,temp.open('xb') as dest:
            shutil.copyfileobj(f,dest,1024*1024)
            dest.flush()
            os.fsync(dest.fileno())
        unchanged()
        check(temp.stat().st_size==size and digest(temp)==h,'Copy mismatch')
        temp.rename(path)
    check(safe(path).st_size==size and digest(path)==h,'Vault integrity error')
    return h,ext

def db():
    c=sqlite3.connect(out/'verified.sqlite',timeout=60)
    c.executescript("""
    create table if not exists objects(hash text primary key,ext text,bytes integer,checked integer,decode text,frames integer);
    create table if not exists copies(device text,version text,fileid text,mtime integer,hash text references objects(hash),primary key(device,version,fileid));
    create table if not exists errors(device text,version text,fileid text,reason text,primary key(device,version,fileid));
    """)
    return c

def summary(c):
    n,size,passed,review=c.execute("select count(*),coalesce(sum(bytes),0),count(case when decode='ok' then 1 end),count(case when decode is not null and decode!='ok' then 1 end) from objects").fetchone()
    copies=c.execute('select count(*) from copies').fetchone()[0]
    errors=c.execute('select count(*) from errors').fetchone()[0]
    print('Source copies',copies,'unique',n,'GB',round(size/1e9,3),'duplicates',copies-n,'decoded',passed,'review',review,'copy errors',errors,flush=True)

def listing(base,stamp):
    dev=mod['sha'](str(base))
    folders={d.name:d for d in mod['versions'](base)}
    folders['current-'+str(stamp)]=base
    with closing(sqlite3.connect((out/'vault.sqlite').as_uri()+'?mode=ro',uri=True,timeout=60)) as idx:
        rows=idx.execute('select version,fileid,bytes,mtime from physical where device=? order by rowid',(dev,)).fetchall()
    for version,key,size,mtime in rows:
        if version not in folders:continue
        check(len(key)==40 and all(ch in '0123456789abcdef' for ch in key),'Invalid file ID')
        parent=folders[version]/key[:2]
        yield (dev,version,key),parent/key,size,mtime

def copy(c):
    done={(a,b,d):m for a,b,d,m in c.execute('select device,version,fileid,mtime from copies')}
    records=[]
    def flush():
        with c:
            for key,mtime,result in records:
                if isinstance(result,str):
                    c.execute('insert or replace into errors values(?,?,?,?)',(*key,result))
                    continue
                h,ext,size=result
                c.execute('insert or ignore into objects values(?,?,?,?,null,null)',(h,ext,size,int(time.time())))
                c.execute('insert into copies values(?,?,?,?,?)',(*key,mtime,h))
                c.execute('delete from errors where device=? and version=? and fileid=?',key)
        records.clear()
    try:
        for base,stamp in mod['roots']():
            for key,path,size,mtime in listing(base,stamp):
                if key in done:
                    check(done[key]==mtime,'Source revision changed')
                    continue
                pause()
                check(safe(base/'Manifest.db').st_mtime_ns==stamp and not (base/'.incomplete').exists(),'New backup in progress')
                try:
                    safe(path.parent.parent,True)
                    safe(path.parent,True)
                    result=(*archive(path,size,mtime),size) if size else 'empty'
                except (FileNotFoundError,PermissionError) as exc:
                    result=type(exc).__name__
                records.append((key,mtime,result))
                done[key]=mtime
                if len(records)>=25:
                    flush()
                    if len(done)%100==0:summary(c)
                time.sleep(settings['idleMilliseconds']/1000)
            check(safe(base/'Manifest.db').st_mtime_ns==stamp,'Backup changed during scan')
    finally:
        if records:flush()
    summary(c)
    print('Copy pass finished',flush=True)

def main():
    low()
    import msvcrt
    out.mkdir(parents=True,exist_ok=True)
    with (out/'copy.lock').open('a+b') as lock,closing(db()) as c:
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        pause()
        if '--inventory' in sys.argv:
            with closing(sqlite3.connect(out/'vault.sqlite',timeout=60)) as idx:
                mod['schema'](idx)
                for base,stamp in mod['roots']():mod['index'](idx,base,stamp)
        end=out/(uuid.uuid4().hex+'.finished')
        proc=subprocess.Popen([sys.executable,'-I','-u',str(Path(__file__).with_name('decode.py')),str(end)])
        try:copy(c)
        finally:end.touch(exist_ok=False)
        check(proc.wait()==0,'Decoder stopped. Check worker log before resuming.')
        summary(c)
        runpy.run_path(str(Path(__file__).with_name('report.py')))['report']()
        print('Pass complete. Check coverage and review counts.',flush=True)

if __name__=='__main__':main()
