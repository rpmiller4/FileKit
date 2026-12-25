"""Build a private, local date guide without reading message text or contacts."""
import datetime,json,os,re,sqlite3
from collections import defaultdict,Counter
from pathlib import Path

def versions(root):
    base=root.parent/'iMazing.Versions/Versions'/root.name
    if not base.is_dir():return []
    return sorted((p for p in base.iterdir() if p.is_dir() and re.match(r'^\d{4}-\d\d-\d\d',p.name)),reverse=True)

def locate(api,root,details):
    h=api['fid']('HomeDomain','Library/SMS/sms.db')
    dates=defaultdict(list)
    wanted={}
    ambiguous=set()
    with api['db'](root/h[:2]/h) as c:
        for i,guid,name,stamp,chat,sent in c.execute("""select a.ROWID,a.guid,a.filename,m.date,l.chat_id,m.is_from_me
        from attachment a join message_attachment_join j on a.ROWID=j.attachment_id
        join message m on m.ROWID=j.message_id left join chat_message_join l on m.ROWID=l.message_id order by m.date"""):
            if i not in details:continue
            date=''
            if stamp:
                seconds=stamp/1e9 if abs(stamp)>1e12 else stamp
                date=datetime.datetime.fromtimestamp(978307200+seconds).astimezone().isoformat(timespec='seconds')
            dates[i].append([date,chat,sent])
            if guid and details[i]['status']!='current' and 'candidate' not in details[i]:
                if guid in wanted and wanted[guid][0]!=i:ambiguous.add(guid)
                wanted[guid]=(i,name)
    for k in ambiguous:wanted.pop(k)
    aliases=defaultdict(set)
    checked=skipped=0
    for d in versions(root):
        p=d/h[:2]/h
        if not p.is_file():continue
        try:
            with api['db'](p) as c:
                for guid,name,size in c.execute("select guid,filename,total_bytes from attachment where filename like '~/Library/SMS/Attachments/%'"):
                    if guid not in wanted or not size or size<=0:continue
                    i,old=wanted[guid]
                    if name!=old:aliases[api['fid']('MediaDomain',name[2:])].add((i,size))
            checked+=1
        except (ValueError,sqlite3.Error):skipped+=1
    print('Historical Messages databases checked',checked,'unreadable',skipped,flush=True)
    for d in [root]+versions(root):
        for prefix in {k[:2] for k in aliases}:
            path=d/prefix
            if not path.is_dir():continue
            with os.scandir(path) as files:
                for f in files:
                    if f.name not in aliases or not f.is_file(follow_symlinks=False):continue
                    actual=f.stat(follow_symlinks=False).st_size
                    for i,size in aliases[f.name]:
                        item=details[i]
                        if size!=actual or 'candidate' in item:continue
                        when='Current' if d==root else d.name[:10]
                        if actual==item['size']:
                            item.update(candidate=when,alternate=True)
                        elif 'possible' not in item:item['possible']=when
    return dates

def rows(details,dates):
    out=[]
    for i,item in details.items():
        code=item['status']
        if 'candidate' in item:code='alternate' if item.get('alternate') else 'older'
        elif 'possible' in item:code='possible'
        links=dates[i] or [['',None,None]]
        for date,chat,sent in links:
            out.append([i,date,chat,sent,item['kind'],code,item.get('candidate',item.get('possible','')),item['size']])
    return out

def save(out,data,asof):
    template=Path(__file__).with_name('dates.html').read_text(encoding='utf8')
    content=template.replace('/*RECORDS*/[]',json.dumps(data,separators=(',',':')).replace('<',r'\u003c')).replace('BACKUP_DATE',asof[:10])
    with out.open('x',encoding='utf8') as f:f.write(content)
    print('Saved private date guide',out.name)
