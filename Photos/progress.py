"""Read-only local console for the FileKit photos-first queue."""
import ctypes, hashlib, json, os, sqlite3, sys, time
from datetime import date,timedelta
from statistics import median
from pathlib import Path
from contextlib import closing

home=Path(__file__).resolve().parents[1]
state=home/'state/photos'
def read(path):return json.loads(path.read_text(encoding='utf-8-sig'))
def connect(path):return closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=3))
def folder(name):return state/hashlib.sha256(name.encode()).hexdigest()[:16]
def color(n,text):return f'\033[{n}m{text}\033[0m' if sys.stdout.isatty() else text
def bar(name,k,n,col):
    length=32
    pct=k/max(n,1)
    fill=min(length,max(int(k>0),int(length*pct)))
    return f'  {name:12} '+color(col,'#'*fill)+color(90,'-'*(length-fill))+f'  {k:>6,} / {n:,}  {pct:5.1%}'
def active():
    try:
        with (state/'queue.lock').open('rb'):return False
    except PermissionError:return True
    except FileNotFoundError:return False

def duration_text(seconds):
    minutes,seconds=divmod(int(max(0,seconds)),60)
    hours,minutes=divmod(minutes,60)
    return f'{hours:02}:{minutes:02}:{seconds:02}'

def calendar_strip(assets,ready,sent):
    days={}
    for a in assets:
        d=date.fromisoformat(a['created'][:10])
        group=days.setdefault(d,[0,0,0])
        group[0]+=1
        group[1]+=a['id'] in ready
        group[2]+=a['id'] in sent
    start,end=min(days),max(days)
    step=((end-start).days//30)+1
    blocks=[]
    for offset in range(0,(end-start).days+1,step):
        vals=[days.get(start+timedelta(days=i),(0,0,0)) for i in range(offset,offset+step)]
        total,staged,verified=map(sum,zip(*vals))
        code,mark=(90,'..') if not total else (92,'##') if verified==total else (93,'+#') if verified else (95,'==') if staged else (94,'--')
        blocks.append(color(code,mark))
    return [f'  CAPTURE   {start} to {end}    {step} day(s) per block',
            '  '+''.join(blocks),'  '+color(92,'## verified')+'   '+color(93,'+# partial')+'   '+color(95,'== staged')+'   '+color(94,'-- waiting')+'   .. empty']

def report():
    with connect(state/'library.sqlite') as c:
        photos,videos=c.execute("select count(distinct case when kind!='video' then asset_key end), count(distinct case when kind='video' then asset_key end) from inventory where status='verified'").fetchone()
        runs=c.execute('select run,items from scans where verified=items').fetchall()
    counts=read(state/'library-counts.local.json')
    speeds=[]
    history=[]
    for run,count in runs:
        db=folder(run)/'telemetry.sqlite'
        if db.exists():
            with connect(db) as c:
                duration=c.execute("select max(case when phase='verified' then at end)-min(at-seconds) from events").fetchone()[0]
            if duration and duration>0:
                speeds.append(duration/count)
                with connect(state/'library.sqlite') as c:
                    size=c.execute("select sum(bytes) from receipts where run=?",(run,)).fetchone()[0]
                if size:history.append((size/count,duration/count))
    cfg=read(home/'progressive.settings.json')
    base=cfg['destination'].rsplit('/',1)[0]
    for num in range(1,1000):
        root=folder(f'{base}/Photos-{num:03}')
        if not (root/'published.json').exists():break
    running=active()
    paused=(state/'pause.txt').exists()
    status='PAUSE REQUESTED' if paused and running else 'RUNNING' if running else 'PAUSED' if paused else 'STOPPED'
    label=color(92 if running and not paused else 93,status)
    lines=['  FILEKIT    /    PHOTO ARCHIVE                         '+time.strftime('%H:%M:%S'),
           '',f'  {label}   Google Drive    /    Photos-{num:03}','','  LIBRARY    verified against reported totals',
           bar('Photos',photos,counts['photos'],92),bar('Videos',videos,counts['videos'],94)]
    if speeds:
        left=max(0,counts['photos']-photos)/3600
        lines+=['',f'  Photos remaining   {min(speeds)*left:.1f} - {max(speeds)*left:.1f} active hours at observed rates']
    staged=verified=throttles=0
    t=None
    phase='Waiting for inventory'
    queue_start=max((p.stat().st_ctime for p in state.glob('photos-queue-*.log')),default=0)
    strip=[]
    sent=set()
    ready=set()
    eta=None
    rate=''
    if (root/'telemetry.sqlite').exists():
        with connect(root/'telemetry.sqlite') as c:
            last=c.execute('select phase,status,at from events order by rowid desc limit 1').fetchone()
            if last:phase=f'{last[0]} / {last[1]}   {int(time.time()-last[2])}s ago'
            throttles=c.execute("select count(*) from events where status='throttle'").fetchone()[0]
            t=c.execute("select min(at-seconds) from events where phase in ('listing','copy') and at>=?",(queue_start,)).fetchone()[0]
    now=time.time()
    elapsed=max(0,now-(t or queue_start or now))
    plan=root/'selection.json'
    n=cfg['items']
    if plan.exists():
        assets=read(plan)['assets']
        n=len(assets)
        total=sum(v['size'] for a in assets for v in a['parts'].values())
        checked=0
        for f in root.glob('part-???.json'):
            chunk=read(f)
            size=len(chunk['assets'])
            staged+=size
            ready.update(a['id'] for a in chunk['assets'])
            receipt=f.with_suffix('.checked.json')
            if receipt.exists() and read(receipt)['Files']==chunk['files']:
                verified+=size
                sent.update(a['id'] for a in chunk['assets'])
                checked+=sum(z['Size'] for z in chunk['files'].values())
        rate=f'  {checked/1e9:.2f} GB verified   /   {total/1e9:.2f} GB source'
        strip=calendar_strip(assets,ready,sent)
        if running and verified<n and history:
            near=sorted(history,key=lambda r:abs(r[0]-total/n))[:3]
            estimate=median(s*n*(0.5+0.5*total/n/b) for b,s in near)
            portion=sum(sum(v['size'] for v in a['parts'].values()) for a in assets if a['id'] in sent)/total
            fraction=(portion+verified/n)/2
            eta=max(0,estimate-elapsed) if not verified else (1-fraction)*(estimate+elapsed)/(1+fraction)
        if checked and running and t and verified<n:
            speed=checked/max(1,time.time()-t)
            rate+=f'   {speed/1e6:.1f} MB/s effective'
    timing='  Awaiting selection' if not plan.exists() else '  Final checks and manifest' if verified==n else '  Estimating'
    if eta:
        timing='  Remaining ~'+duration_text(eta)+'      Readback by ~'+time.strftime('%b %d %H:%M',time.localtime(now+eta))
    if running:
        lines[3:4]=[color(96,'  Volume elapsed '+duration_text(elapsed)+'    Queue elapsed '+duration_text(now-(queue_start or now))),color(96,timing),'']
        if eta:
            ticks=min(39,int(40*elapsed/(elapsed+eta)))
            lines[5]='  Time estimate   '+color(96,'='*ticks+'>')+color(90,'-'*(39-ticks))
    lines+=['',*strip]
    lines+=['','  CURRENT VOLUME    '+phase,bar('Staged',staged,n,95),bar('Read back',verified,n,92),rate,
            '',f'  Drive throttles    {throttles} failed operations in this volume',
            '  Standalone videos deferred    /    Live Photo clips included','',
            '  M  Open latest volume map      Q  Close monitor only',
            '  Refresh every 5s    /    Estimates exclude stops and video pass']
    target=root/'Completion.html'
    if not target.exists():target=folder(f'{base}/Photos-{num-1:03}')/'Completion.html'
    return lines,target

if __name__=='__main__':
    if '--once' in sys.argv:
        print(*report()[0],sep=chr(10))
    else:
        import msvcrt
        kernel=ctypes.windll.kernel32
        kernel.SetConsoleTitleW('FileKit  |  Google Drive progress')
        handle=kernel.GetStdHandle(-11)
        mode=ctypes.c_ulong()
        kernel.GetConsoleMode(handle,ctypes.byref(mode))
        kernel.SetConsoleMode(handle,mode.value|4)
        target=None
        while True:
            try:lines,target=report()
            except (sqlite3.Error,OSError,ValueError) as ex:lines=['Refreshing local checkpoints... '+type(ex).__name__]
            print('\033[H\033[2J'+chr(10).join(lines),flush=True)
            for _ in range(50):
                if msvcrt.kbhit():
                    key=msvcrt.getwch().lower()
                    if key=='q':sys.exit()
                    if key=='m' and target and target.is_file():os.startfile(target)
                time.sleep(.1)
