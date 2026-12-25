"""Metadata-only audit of a completed local iMazing Messages backup."""
from pathlib import Path
from collections import Counter,defaultdict
from contextlib import closing
import hashlib,os,sqlite3,json,plistlib,sys,datetime,re,runpy

def load(p):
    return plistlib.loads(p.read_bytes())

def db(p):
    if any(Path(str(p)+suffix).exists() for suffix in ('-wal','-journal')):
        raise ValueError('Database has sidecars. Wait for backup completion.')
    con=sqlite3.connect(p.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)
    con.execute('pragma query_only=on')
    con.execute('pragma trusted_schema=off')
    return closing(con)

def fid(domain,path):
    return hashlib.sha1((domain+'-'+path).encode()).hexdigest()

def category(mime,name):
    kind=(mime or '').split('/')[0].lower()
    if kind in ('image','video'):return kind
    if mime and mime!='application/octet-stream':return None
    ext=Path(name or '').suffix.lower()
    if ext in ('.mov','.m4v','.mp4','.3gp','.avi','.webm'):return 'video'
    if ext in ('.png','.gif','.heic','.jpg','.jpeg','.heif','.tiff','.webp','.dng','.avif'):return 'image'

def index(root):
    with db(root/'Manifest.db') as c:
        rows=c.execute("""select relativePath,fileID from Files
            where relativePath glob 'Library/SMS/*' and flags=1 and domain='MediaDomain'""")
        out={}
        for path,h in rows:
            if path in out or h!=fid('MediaDomain',path):raise ValueError('Ambiguous manifest')
            out[path]=h
        sms=c.execute("select fileID from Files where domain='HomeDomain' and relativePath='Library/SMS/sms.db'").fetchall()
        if sms!=[(fid('HomeDomain','Library/SMS/sms.db'),)]:raise ValueError('Missing or ambiguous Messages database')
        if c.execute("select 1 from Files where relativePath in ('Library/SMS/sms.db-wal','Library/SMS/sms.db-journal')").fetchone():raise ValueError('Snapshot requires journal replay')
        return out,sms[0][0]

def collect(root,details=None):
    idx,h=index(root)
    sms=root/h[:2]/h
    counts=defaultdict(Counter)
    targets=defaultdict(list)
    extras=Counter()
    with db(sms) as c:
        extras['dangling_links']=c.execute('select count(*) from message_attachment_join j left join attachment a on a.ROWID=j.attachment_id where a.ROWID is null').fetchone()[0]
        for rowid,filename,mime,size,sticker,hidden,cloud,linked in c.execute("""select ROWID,filename,mime_type,total_bytes,is_sticker,hide_attachment,
            ck_record_id is not null,ROWID in (select attachment_id from message_attachment_join)
            from attachment"""):
            kind=category(mime,filename)
            if not kind:
                if linked and not mime:extras['unclassified_mime_missing']+=1
                continue
            if not linked:extras['unlinked_'+kind]+=1;continue
            if sticker:extras['stickers']+=1;continue
            if hidden:extras['hidden_'+kind]+=1;continue
            counter=counts[kind]
            counter['records']+=1
            if details is not None:details[rowid]=dict(kind=kind,size=size,status='no_path')
            if not filename:counter['no_path']+=1;continue
            if not filename.startswith('~/Library/SMS/Attachments/'):
                counter['temporary_or_other']+=1;continue
            path=filename[2:]
            key=fid('MediaDomain',path)
            if path not in idx:
                status='absent_manifest'
            else:
                f=root/key[:2]/key
                try:actual=f.stat().st_size
                except FileNotFoundError:status='missing_file'
                else:
                    if not actual:status='empty'
                    elif not size or size<0:status='unknown_size'
                    elif size!=actual:status='size_mismatch'
                    else:
                        counter['present_size_match']+=1
                        counter['present_bytes']+=actual
                        if details is not None:details[rowid]['status']='current'
                        continue
            counter[status]+=1
            if cloud:counter['unconfirmed_with_cloud_id']+=1
            if details is not None:details[rowid]['status']=status
            targets[key].append((kind,size,rowid))
    return dict(counts=counts,other=extras),targets

def history(root,targets,details=None):
    path=root.parent/'iMazing.Versions/Versions'/root.name
    versions=sorted((d for d in path.iterdir() if d.is_dir() and re.match(r'^\d{4}-\d\d-\d\d',d.name)),reverse=True) if path.exists() else []
    results=Counter()
    remaining=dict(targets)
    for n,d in enumerate(versions,1):
        for prefix in {h[:2] for h in remaining}:
            shard=d/prefix
            if not shard.is_dir():continue
            with os.scandir(shard) as files:
                for f in files:
                    if f.name not in remaining or not f.is_file(follow_symlinks=False):continue
                    size=f.stat(follow_symlinks=False).st_size
                    unresolved=[]
                    for kind,expected,rowid in remaining[f.name]:
                        if size>0 and size==expected:
                            results[kind]+=1
                            if details is not None:details[rowid]['candidate']=d.name[:10]
                        else:unresolved.append((kind,expected,rowid))
                    if unresolved:remaining[f.name]=unresolved
                    else:del remaining[f.name]
        if n%5==0:print('Version folders scanned',n,'of',len(versions),dict(results),flush=True)
    return dict(folders=len(versions),candidate_matches=results)

def main():
    prefs=Path(os.environ['APPDATA'])/'iMazing/Prefs/BackupLocations.plist'
    for location in load(prefs):
        for manifest in Path(location).glob('*/Manifest.plist'):
            root=manifest.parent
            if load(manifest)['IsEncrypted']:
                print('Encrypted backup requires iMazing export');continue
            if (root/'.incomplete').exists() or load(root/'Status.plist')['SnapshotState']!='finished':
                print('Skipped unfinished backup');continue
            stamp=(root/'Manifest.db').stat().st_mtime_ns
            version=load(root/'Info.plist')['Last Backup Date']
            details={}
            result,targets=collect(root,details)
            result['date']=version.replace(tzinfo=datetime.timezone.utc).astimezone().isoformat()
            print(json.dumps(result,indent=2),flush=True)
            guide=None
            if '--history' in sys.argv or '--dates' in sys.argv:
                result['history']=history(root,targets,details)
                if '--dates' in sys.argv:
                    guide=runpy.run_path(str(Path(__file__).with_name('dates.py')))
                    links=guide['locate'](globals(),root,details)
                    for item in details.values():
                        if item.get('alternate'):result['history']['candidate_matches'][item['kind']]+=1
                print(json.dumps(result['history']),flush=True)
                result['unresolved']={k:c['records']-c['present_size_match']-result['history']['candidate_matches'][k]
                                      for k,c in result['counts'].items()}
                print('Unresolved',result['unresolved'])
            if (stamp!=(root/'Manifest.db').stat().st_mtime_ns or (root/'.incomplete').exists()
                or load(root/'Info.plist')['Last Backup Date']!=version
                or load(root/'Status.plist')['SnapshotState']!='finished'):
                raise ValueError('Backup changed during scan')
            if '--report' in sys.argv or guide:
                out=Path(__file__).resolve().parents[1]/'state/messages'
                out.mkdir(parents=True,exist_ok=True)
                tag=datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
                with (out/('audit-'+tag+'.json')).open('x') as f:json.dump(result,f,indent=2)
                if guide:guide['save'](out/('dates-'+tag+'.html'),guide['rows'](details,links),result['date'])
if __name__=='__main__':main()
