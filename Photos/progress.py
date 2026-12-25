"""Read-only local console for the FileKit photos-first queue."""
import ctypes, hashlib, json, os, sqlite3, sys, time
import runpy, shutil
from datetime import date
from statistics import median
from pathlib import Path
from contextlib import closing

home=Path(__file__).resolve().parents[1]
state=home/'state/photos'
capture=runpy.run_path(str(home/'Photos/capture.py'))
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

batches=runpy.run_path(str(home/'Photos/batches.py'))['batches']

def stop_reason(root,log):
    audit=max(root.glob('audit-*.json'),default=None)
    if audit:
        review=read(audit)['review']
        if review:
            i,role,*_=review[0]
            return f'Audit needs review   Item {i} / {role}   {len(review)} flagged'
    if log and log.with_suffix('.err').exists():
        with log.with_suffix('.err').open('rb') as f:
            f.seek(max(0,log.with_suffix('.err').stat().st_size-8192))
            msg=f.read().decode(errors='replace').lower()
        for key,label in [('space reserve','Low disk space'),('invalid_grant','Drive sign-in expired'),
                          ('authentication','Sign-in failed'),('rate limit','Rate limit'),
                          ('timeout','Transfer timed out'),('mismatch','Verification mismatch'),
                          ('rclone','Drive operation failed'),('stopped |','Worker failed')]:
            if key in msg:return label+'   See '+log.with_suffix('.err').name
    return 'No active worker. Check the last queue log before continuing.'

dashboard=runpy.run_path(str(home/'Photos/dashboard.py'))
pipeline=runpy.run_path(str(home/'Photos/pipeline.py'))
messages=runpy.run_path(str(home/'Messages/panel.py'))
def report(view='summary',page=0):
    cfg=read(home/'progressive.settings.json')
    base=cfg['destination'].rsplit('/',1)[0]
    for num in range(1,1000):
        root=folder(f'{base}/Photos-{num:03}')
        if not (root/'published.json').exists():break
    with connect(state/'library.sqlite') as c:
        photos,videos=c.execute("select count(distinct case when kind!='video' then asset_key end), count(distinct case when kind='video' then asset_key end) from inventory where status='verified'").fetchone()
        runs=c.execute("""select run,items,(select sum(bytes) from receipts r where r.run=s.run)
                          from scans s where verified=items and run like ? order by run desc""",
                       (base+'/Photos-%',)).fetchall()
    counts=read(state/'library-counts.local.json')
    history=[]
    recent=[]
    speeds=[]
    for run,count,size in runs:
        path=folder(run)
        marker=path/'published.json'
        db=path/'telemetry.sqlite'
        if not size or not marker.exists() or not db.exists():continue
        with connect(db) as c:
            start,end=c.execute("select min(at-seconds),max(case when phase='verified' then at end) from events").fetchone()
        if start and end and end>start:
            history.append((size/count,(end-start)/count))
            recent.append(path)
            finish=path/'released.json'
            speeds.append(((finish if finish.exists() else marker).stat().st_mtime-start)/count)
        if len(history)==5:break
    running=active()
    paused=(state/'pause.txt').exists()
    status='PAUSE REQUESTED' if paused and running else 'RUNNING' if running else 'PAUSED' if paused else 'STOPPED'
    label=color(92 if running and not paused else 93,status)
    lines=['  FILEKIT   /   '+label+'   /   Google Drive                         '+time.strftime('%H:%M:%S'),
           '  LIBRARY   Drive readback against reported totals   /   Photos first',
           bar('Photos',photos,counts['photos'],92),bar('Videos',videos,counts['videos'],94)]
    if speeds and photos<counts['photos']:
        left=max(0,counts['photos']-photos)
        seconds=median(speeds)*left
        lines.append(f'  {left:,} photos left   ~{seconds/3600:.1f} active hours   Median of last {len(speeds)} folders')
    lines.append(f"  {max(0,counts['videos']-videos):,} standalone videos deferred   Live Photo clips travel with stills")
    prior=folder(f'{base}/Photos-{num-1:03}')
    cleaning=running and (home/'buffer.local.json').exists() and read(home/'buffer.local.json').get('releaseAfterPublication') is True and not (root/'telemetry.sqlite').exists() and (prior/'published.json').exists() and not (prior/'released.json').exists()
    title='NEXT FOLDER' if cleaning or (not running and not (root/'selection.json').exists()) else 'DRIVE FOLDER'
    lines+=['',color(96,f'  {title}   {base.split(":",1)[-1]}/Photos-{num:03}   /   {num-1} photo folders published')]
    primary=None
    staged=verified=throttles=0
    t=None
    log=max(state.glob('photos-queue-*.log'),key=lambda p:p.stat().st_ctime,default=None)
    queue_start=log.stat().st_ctime if log else 0
    parts=done=waiting_bytes=0
    activity='Checking Drive and selecting from iCloud'
    age=0
    assets=[]
    sent=set()
    ready=set()
    eta=None
    rate=''
    if (root/'telemetry.sqlite').exists():
        with connect(root/'telemetry.sqlite') as c:
            last=c.execute('select phase,status,at from events order by rowid desc limit 1').fetchone()
            if last:
                age=max(0,int(time.time()-last[2]))
                activity={'download':'Downloading from iCloud','inventory':'Selecting from iCloud',
                    'stage':'Packaging local files','sending':'Uploading to Drive','copy':'Upload finished',
                    'checking':'Reading back from Drive','readback':'Comparing Drive checksums',
                    'verified':'Batch verified','listing':'Checking Drive contents','backoff':'Waiting to retry',
                    'limit':'Drive rate limit','profile':'Checking Drive profile'}.get(last[0],activity)
                if last[1]!='ok' and last[0]!='profile':activity+=' / '+last[1]
            primary=c.execute("select workers,item,phase,at,delay from events where item like 'tps=%' order by rowid desc limit 1").fetchone()
            throttles=c.execute("select count(*) from events where status='throttle' and (phase='backoff' or item='')").fetchone()[0]
            t=c.execute("select min(at-seconds) from events where phase in ('listing','copy') and at>=?",(queue_start,)).fetchone()[0]
    now=time.time()
    elapsed=max(0,now-(t or queue_start or now))
    plan=root/'selection.json'
    n=cfg['items']
    if plan.exists():
        assets=read(plan)['assets']
        n=len(assets)
        planned=sum(1 for group in batches(assets,cfg))
        dates=[a['created'][:10] for a in assets]
        live=sum('motion' in a['parts'] for a in assets)
        lines.append(f'  Captured {min(dates)} to {max(dates)}   {n:,} photos including {live:,} Live')
        total=sum(v['size'] for a in assets for v in a['parts'].values())
        checked=0
        for f in root.glob('part-???.json'):
            chunk=read(f)
            size=len(chunk['assets'])
            parts+=1
            staged+=size
            ready.update(a['id'] for a in chunk['assets'])
            receipt=f.with_suffix('.checked.json')
            if receipt.exists() and read(receipt)['Files']==chunk['files']:
                done+=1
                verified+=size
                sent.update(a['id'] for a in chunk['assets'])
                checked+=sum(z['Size'] for z in chunk['files'].values())
            else:waiting_bytes+=sum(z['Size'] for z in chunk['files'].values())
        rate=f'  {checked/1e9:.2f} GB verified   /   {total/1e9:.2f} GB source'
        if running and verified<n and history:
            near=sorted(history,key=lambda r:abs(r[0]-total/n))[:3]
            estimate=median(s*n*(0.5+0.5*total/n/b) for b,s in near)
            portion=sum(sum(v['size'] for v in a['parts'].values()) for a in assets if a['id'] in sent)/total
            fraction=(portion+verified/n)/2
            eta=max(0,estimate-elapsed) if not verified else (1-fraction)*(estimate+elapsed)/(1+fraction)
        if checked and running and t and verified<n:
            speed=checked/max(1,time.time()-t)
            rate+=f'   {speed/1e6:.1f} MB/s effective'
    if not running:
        lines.append(color(93,'  '+('Paused between folders' if paused else stop_reason(root,log))))
    else:
        if verified==n:activity='Publishing manifest' if any(root.glob('complete-*.json')) else 'Auditing files and Live pairs'
        elif not assets:activity='Selecting photos from iCloud / checking Drive'
        if cleaning:activity=f'Finishing Photos-{num-1:03} / local buffer check'
        lines.append(color(93 if age>180 else 96,f'  {activity}'+(f'   Last event {age}s ago' if age else '')))
        timing='  Folder elapsed '+duration_text(elapsed)+'   Queue '+duration_text(now-(queue_start or now))
        if eta:timing+='   Readback ~'+time.strftime('%H:%M',time.localtime(now+eta))
        if not cleaning:lines.append(timing)
        if eta:
            ticks=min(31,int(32*elapsed/(elapsed+eta)))
            lines.append('  Time estimate '+color(96,'='*ticks+'>')+color(90,'-'*(31-ticks))+'  ~'+duration_text(eta)+' left')
    if assets:
        lines+=[f'  Transfer batches   {parts}/{planned} staged locally   {done}/{planned} verified on Drive',
                bar('Local stage',staged,n,95),bar('Drive check',verified,n,92),rate]
    else:
        lines.append(f"  Target up to {cfg['items']:,} photos   Transfer batches up to {cfg['batchItems']} items")
    with connect(state/'library.sqlite') as db:
        rows=capture['collect'](db,state,assets,ready,sent,f'Photos-{num:03}')
    tracks=capture['tracks'](rows,color)
    if '--export' in sys.argv or not '--once' in sys.argv:
        signature=(len(rows),photos,videos,staged,verified,num,date.today())
        if signature!=getattr(report,'exported',None) and rows:
            capture['export'](home,state,rows)
            report.exported=signature
    released=list(state.glob('*/released.json'))
    saved=sum(read(p)['bytes'] for p in released)
    pending=sum(not (p.parent/'released.json').exists() for p in state.glob('*/published.json'))
    policy=home/'buffer.local.json'
    auto=policy.exists() and read(policy).get('releaseAfterPublication') is True
    buffer=f"  Local buffer   {'auto' if auto else 'keep'}   {saved/1e9:.2f} GB released   Published still local {pending}"
    lines+=[buffer,f'  Drive throttles   {throttles} in this folder    Refresh every 5s',
            '  T  Explore dates & files    M  Folder map    Q  Close monitor']
    upcoming=folder(f'{base}/Photos-{num+1:03}')
    lead=dashboard['lead'](state,upcoming,num,staged-verified,waiting_bytes,read)
    org,detail=dashboard['organizer'](state,connect,folder,bar,color)
    footer='  I  iMazing   Y  Months   C  Capture years   T  Dates   M  Map   Q  Close'
    height=shutil.get_terminal_size((90,32)).lines-1
    msg,expanded=messages['panel'](home/'state/messages/vault',bar,color)
    if getattr(report,'sample',None)!=recent:
        report.metrics=pipeline['recent'](recent)
        report.sample=recent
    speeds_line=pipeline['line'](report.metrics)
    limits=lines[-2]
    if primary:
        slots,tps,op,at,wait=primary
        delay=max(0,int(at+wait-now+0.99))
        limits=f'  Primary   {slots} transfers   {tps[4:]} HTTP/s cap   {throttles} throttles'
        if delay:limits+=f'   Backoff {delay}s'
    lines=lines[:-3]+[color(95,lead),limits,speeds_line,*org,buffer]
    source_line=pipeline['live'](upcoming,connect,num+1) or pipeline['live'](root,connect,num)
    if source_line:lines.insert(lines.index(speeds_line),source_line)
    if view=='messages':
        lines=[lines[0],*(expanded or ['  No Messages inventory found.']),'','  I  Summary   Q  Close monitor']
    elif view=='months' and detail:
        size=max(1,height-len(org)-4)
        pages=max(1,(len(detail)-2)//size+1)
        pos=1+(page%pages)*size
        lines=[lines[0],*org,detail[0],*detail[pos:pos+size],
               f'  Page {page%pages+1}/{pages}   N  Next   P  Previous   Y  Summary   Q  Close monitor']
    elif view=='years':
        lines=[*lines[:6],*tracks,lead,*org,'  C  Summary   Y  Months   T  Explore   Q  Close monitor']
    else:
        lines+=msg
        if len(lines)+len(tracks)+1<=height:lines+=tracks
        if len(lines)+1>height:lines=[x for x in lines if x and 'Time estimate' not in x and 'LIBRARY   ' not in x]
        for label in ('Local buffer','Folder elapsed','Recent MB/s','Captured ','Transfer batches',
                      'standalone videos deferred','Staged ahead','Organizer   ','Primary   ','Local stage','iCloud '):
            if len(lines)+1<=height:break
            lines=[x for x in lines if label not in x]
        if len(lines)+1>height and msg:
            lines=[lines[0],*lines[1:max(1,height-len(msg)-2)],*msg]
        lines.append(footer)
    target=root/'Completion.html'
    if not target.exists():target=folder(f'{base}/Photos-{num-1:03}')/'Completion.html'
    return lines,target

if __name__=='__main__':
    if '--once' in sys.argv:
        print(*report('messages' if '--messages' in sys.argv else 'summary')[0],sep=chr(10))
    else:
        import msvcrt
        kernel=ctypes.windll.kernel32
        kernel.SetConsoleTitleW('FileKit  |  Photos + iMazing')
        handle=kernel.GetStdHandle(-11)
        mode=ctypes.c_ulong()
        kernel.GetConsoleMode(handle,ctypes.byref(mode))
        kernel.SetConsoleMode(handle,mode.value|4)
        target=None
        view,page="summary",0
        while True:
            try:lines,target=report(view,page)
            except (sqlite3.Error,OSError,ValueError) as ex:lines=['Refreshing local checkpoints... '+type(ex).__name__]
            print('\033[H\033[2J'+chr(10).join(lines),flush=True)
            for _ in range(50):
                if msvcrt.kbhit():
                    key=msvcrt.getwch().lower()
                    if key=='q':sys.exit()
                    if key in ('y','c','i'):
                        new={'y':'months','c':'years','i':'messages'}[key]
                        view,page=('summary' if view==new else new),0
                        break
                    if key in ('n','p') and view=='months':
                        page+=1 if key=='n' else -1
                        break
                    if key=='t' and (state/'Capture.html').exists():os.startfile(state/'Capture.html')
                    if key=='m' and target and target.is_file():os.startfile(target)
                time.sleep(.1)
