"""Aggregate verified and pending capture dates for the local status view."""
from collections import Counter
from datetime import date
import json,os,time,uuid

def collect(c,state,assets,ready,sent,volume):
    known={}
    for p in state.glob('*/deferred-*.json'):
        data=json.loads(p.read_text(encoding='utf8'))
        for uid,(dt,name) in data.get('video_dates',{}).items():
            known[uid]=[dt[:19],1,'waiting',name,'Deferred']
    for uid,dt,kind,status,name,run in c.execute('SELECT asset_key,captured,kind,status,source_name,run FROM inventory ORDER BY status=\'verified\''):
        known[uid]=[dt[:19],int(kind=='video'),status,name or kind,run.split('/')[-1]]
    for a in assets:
        uid=a['id']
        known[uid]=[a['created'][:19],int(a['video']),'verified' if uid in sent else 'staged' if uid in ready else 'waiting',a['filename'],volume]
    return sorted(known.values(),key=lambda x:x[0],reverse=True)

def tracks(rows,color):
    today=date.today()
    first=min([today.year]+[int(x[0][:4]) for x in rows])
    step=(today.year-first)//26+1
    years=list(range(first,today.year+1,step))
    out=['  CAPTURE YEAR   '+''.join(str(i)[2:] if j%2==0 else '  ' for j,i in enumerate(years)) .rstrip()+'  NOW']
    for kind,label in enumerate(('Photos','Videos')):
        group=[r for r in rows if r[1]==kind]
        bins=Counter(((int(r[0][:4])-first)//step,r[2]=='verified') for r in group)
        markers=[]
        for i,_ in enumerate(years):
            yes,no=bins[i,True],bins[i,False]
            code,mark=(93,'+-') if yes and no else (92,'##') if yes else (94,'--') if no else (90,'..')
            markers.append(color(code,mark))
        out.append(f'  {label:15}'+''.join(markers))
    out+=['  ## known verified   +- partial   -- waiting   .. unknown']
    for kind,label in enumerate(('Photo','Video')):
        group=[r for r in rows if r[1]==kind and r[2]=='verified' and r[0][:10]<=str(today)]
        older=next((r for r in group if r[4].startswith('Photos-')),None)
        recent=group[0] if group else None
        when=recent[0][:10] if recent else 'unknown'
        age=(today-date.fromisoformat(when)).days if recent else '?'
        out.append(f'  {label:6}  Newest verified {when} ({age}d ago)   Queue '+(older[0][:10] if older else 'deferred'))
    return out

def export(home,state,rows):
    path=state/'Capture.html'
    payload=json.dumps(rows,separators=(',',':')).replace('<',r'\u003c')
    page=(home/'Photos/capture.html').read_text(encoding='utf8').replace('/*ROWS*/[]',payload).replace('/*STAMP*/0',str(int(time.time()*1000)))
    tmp=path.with_suffix('.'+uuid.uuid4().hex+'.tmp')
    tmp.write_text(page,encoding='utf8')
    os.replace(tmp,path)
