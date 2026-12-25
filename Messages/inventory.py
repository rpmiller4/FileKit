"""Index media references in iMazing's current backup and physical version stores."""
from pathlib import Path
import hashlib,os,sqlite3,runpy,json,time,stat,datetime,sys
from contextlib import closing
home=Path(__file__).resolve().parents[1]
audit=runpy.run_path(str(home/'Messages/audit.py'))
versions=runpy.run_path(str(home/'Messages/dates.py'))['versions']
fid=audit['fid']
sms=fid('HomeDomain','Library/SMS/sms.db')
out=home/'state/messages/vault'
def sha(data):return hashlib.sha256(data.encode()).hexdigest()
def check(ok,msg):
    if not ok:raise ValueError(msg)
def safe(p,directory=False):
    st=p.lstat()
    check(not getattr(st,'st_file_attributes',0)&0x400 and (stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode)),'Unexpected link or file type')
    return st
def roots():
    for loc in audit['load'](Path(os.environ['APPDATA'])/'iMazing/Prefs/BackupLocations.plist'):
        for manifest in Path(loc).glob('*/Manifest.plist'):
            base=manifest.parent
            safe(base,True)
            check(not audit['load'](manifest)['IsEncrypted'],'Encrypted backup requires iMazing export')
            check(not (base/'.incomplete').exists() and audit['load'](base/'Status.plist')['SnapshotState']=='finished','Backup in progress')
            stamp=safe(base/'Manifest.db').st_mtime_ns
            yield base,stamp
def schema(c):
    c.executescript("""
    create table if not exists sources(device,version,stamp,status,primary key(device,version));
    create table if not exists refs(device,version,attachment,rownum,kind,fileid,expected,linked,hidden,sticker,primary key(device,version,rownum));
    create index if not exists refs_source on refs(device,fileid);
    create table if not exists matches(device,version,fileid,kind,primary key(device,version,fileid));
    create table if not exists physical(device,version,fileid,bytes,mtime,primary key(device,version,fileid));
    """)
def index(c,base,stamp):
    dev=sha(str(base))
    dirs=[base]+versions(base)
    for n,d in enumerate(dirs):
        safe(d,True)
        check(d.resolve().is_relative_to(base.parent.resolve()),'Unexpected version location')
        key=d.name if n else 'current-'+str(stamp)
        p=d/sms[:2]/sms
        if not p.is_file():continue
        safe(p.parent,True)
        sig=safe(p).st_mtime_ns
        if c.execute('select 1 from sources where device=? and version=? and stamp=?',(dev,key,sig)).fetchone():continue
        refs=[]
        with audit['db'](p) as db:
            for i,guid,name,mime,size,hidden,sticker,linked in db.execute("""select rowid,guid,filename,mime_type,total_bytes,hide_attachment,is_sticker,
                rowid in (select attachment_id from message_attachment_join) from attachment"""):
                kind=audit['category'](mime,name)
                if not kind:continue
                h=fid('MediaDomain',name[2:]) if name and name.startswith('~/Library/SMS/Attachments/') else None
                refs.append((dev,key,sha(guid or key+str(i)),i,kind,h,size,linked,hidden,sticker))
        check(safe(p).st_mtime_ns==sig,'Messages database changed')
        with c:
            c.executemany('insert into refs values(?,?,?,?,?,?,?,?,?,?)',refs)
            c.execute("insert into sources values(?,?,?,'indexed')",(dev,key,sig))
        print('Indexed version',n,'media references',len(refs),flush=True)
    print('Discovering physical copies',len(dirs),'stores',flush=True)
    ids={r[0] for r in c.execute('select distinct fileid from refs where device=? and fileid is not null',(dev,))}
    for n,d in enumerate(dirs):
        key=d.name if n else 'current-'+str(stamp)
        found=[]
        for prefix in sorted({h[:2] for h in ids}):
            shard=d/prefix
            if not shard.is_dir():continue
            safe(shard,True)
            with os.scandir(shard) as files:
                for f in files:
                    if f.name not in ids:continue
                    st=f.stat(follow_symlinks=False)
                    check(stat.S_ISREG(st.st_mode) and not getattr(st,'st_file_attributes',0)&0x400,'Unsafe source')
                    found.append((dev,key,f.name,st.st_size,st.st_mtime_ns))
        with c:c.executemany('insert or ignore into physical values(?,?,?,?,?)',found)
        print('Store',n,'media files',len(found),flush=True)
    check(safe(base/'Manifest.db').st_mtime_ns==stamp,'Backup changed')
if __name__=='__main__':
    out.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(out/'vault.sqlite',timeout=60)) as c:
        schema(c)
        for b,stamp in roots():index(c,b,stamp)
        print('Inventory complete',c.execute('select count(*),sum(bytes) from physical').fetchone())
