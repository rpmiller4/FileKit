"""Create a private CSV linking backup versions to verified local media."""
import csv,datetime,sqlite3,re
from collections import Counter,defaultdict
from contextlib import closing
from pathlib import Path
root=Path(__file__).resolve().parents[1]/'state/messages/vault'

def report():
    with closing(sqlite3.connect((root/'verified.sqlite').as_uri()+'?mode=ro',uri=True,timeout=30)) as c:
        c.execute('attach ? as idx',((root/'vault.sqlite').as_uri()+'?mode=ro',))
        c.execute('pragma query_only=on')
        c.execute('begin')
        rows=c.execute("""select p.device,p.version,p.fileid,p.bytes,o.hash,o.ext,o.decode,o.frames,e.reason
              from physical p left join copies m using(device,version,fileid)
              left join objects o on m.hash=o.hash left join errors e using(device,version,fileid)""").fetchall()
        refs=c.execute("""select distinct device,fileid,kind,expected from refs where fileid is not null""").fetchall()
        byid=defaultdict(set)
        for dev,key,kind,size in refs:byid[dev,key].add((kind,size))
        current=c.execute("""select device,rownum,kind,fileid,expected,attachment from refs r
          where version=(select max(version) from sources where device=r.device and version like 'current-%')
          and linked=1 and hidden=0 and sticker=0""").fetchall()
    stamp=datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    files=root/('sources-'+stamp+'.csv')
    linked=root/('coverage-'+stamp+'.csv')
    candidates=defaultdict(set)
    counts=Counter()
    with files.open('x',newline='',encoding='utf-8-sig') as f:
        w=csv.writer(f)
        w.writerow(['Version folder','Source file ID','Bytes','SHA256','Decode','Frames','Size and media type match a recorded version','Vault path'])
        for dev,version,key,size,h,ext,status,frames,error in rows:
            if not re.fullmatch(r'(current-\d+|\d{4}-\d{2}-\d{2}[\w .:-]*)',version):version='historical'
            media='video' if ext in ('mp4','mov','3gp') else 'image'
            match=bool(h and (media,size) in byid[dev,key])
            path='objects/'+h[:2]+'/'+h+'.'+ext if h else ''
            w.writerow([version,key,size,h,status or error or 'pending',frames,match,path])
            if status=='ok' and match:candidates[dev,key,media,size].add(path)
    with linked.open('x',newline='',encoding='utf-8-sig') as f:
        w=csv.writer(f)
        w.writerow(['Device key','Attachment row','Media','Expected bytes','Result','Local path'])
        for dev,i,kind,key,size,uid in current:
            paths=candidates[dev,key,kind,size]
            status='one decoded size match' if len(paths)==1 else 'multiple variants' if paths else 'no confirmed match yet'
            counts[status]+=1
            w.writerow([dev[:12],i,kind,size,status,' | '.join(sorted(paths))])
    print(files.name,linked.name,dict(counts),flush=True)

if __name__=='__main__':report()
