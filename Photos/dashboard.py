"""Read-only metrics for the by-date collection and staging pipeline."""
from collections import Counter
import re, time

def busy(path):
    import msvcrt
    try:
        with path.open('r+b') as lock:
            try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:return True
            lock.seek(0)
            msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1)
    except FileNotFoundError:pass
    return False

def rates(points,start):
    # One row per committed readback timestamp, newest first.
    sample=[p for p in points if p[0]>start][:6]
    if len(sample)>5 or not start:
        if len(sample)<2:return None
        start=sample.pop()[0]
    if not sample:return None
    span=sample[0][0]-start
    if span<=0:return None
    return (sum(p[1] for p in sample)*60/span,sum(p[2] for p in sample)/1e6/span,len(sample))

def phase(log):
    if not log:return 'Working'
    with log.open('rb') as stream:
        stream.seek(max(0,log.stat().st_size-8192))
        text=stream.read().decode(errors='replace')
    matches=re.findall(r'/(Photos-\d+|Archive-\d+) part-(\d+) starting',text)
    name=' part-'.join(matches[-1]) if matches else ''
    last=text.strip().split('\n')[-1]
    for key,title in [('Uploading','Uploading'),('Reading back','Reading back'),('Fetching','Fetching'),
                      ('readback verified','Verified'),('starting','Preparing')]:
        if key in last:return f'{title} {name}'
    return 'Working'

def published(state,connect,folder):
    with connect(state/'library.sqlite') as db:
        runs=tuple(r for r,n in db.execute('select run,items from scans where items=verified order by run')
                   if (folder(r)/'published.json').exists())
        if getattr(published,'key',None)!=(state,runs):
            months=Counter()
            files=0
            for run in runs:
                months.update(dict(db.execute('select substr(captured,1,7),count(*) from inventory where run=? group by 1',(run,))))
                files+=db.execute('select count(*) from components where run=?',(run,)).fetchone()[0]
            published.data=months,files
            published.key=state,runs
    return published.data

def organizer(state,connect,folder,bar,color):
    root=state/'by-date'
    path=root/'organized.sqlite'
    if not path.exists():return [],[]
    months,total=published(state,connect,folder)
    with connect(path) as db:
        done=dict(db.execute("select substr(captured,1,7),count(*) from organized where role='original' group by 1"))
        files=db.execute('select count(*) from organized').fetchone()[0]
        points=db.execute("""select cast(strftime('%s',checked_utc) as integer),count(*),sum(bytes)
                         from organized group by checked_utc order by checked_utc desc limit 6""").fetchall()
    log=max(state.glob('organize-*.log'),key=lambda p:p.stat().st_ctime,default=None)
    running=busy(root/'worker.lock')
    paused=(root/'pause.txt').exists()
    status=('Pausing' if paused else phase(log)) if running else ('Paused' if paused else 'Caught up' if files==total else 'Stopped')
    speed=rates(points,log.stat().st_ctime if log else 0)
    complete=sum(done.get(k)==v for k,v in months.items())
    lines=[color(96 if running or files==total else 93,'  YEAR / MONTH   Google Drive / Photos    '+status),
           bar('Files',files,total,96),
           f'  {sum(done.values()):,} / {sum(months.values()):,} items    {complete}/{len(months)} months complete in published archive']
    if speed and running and total>files:
        per_min,mbps,n=speed
        hours=(total-files)/per_min/60
        label='early' if n<3 else 'recent'
        lines.append(f'  {per_min:.1f} files/min   {mbps:.2f} MB/s   Published backlog ~{hours:.1f}h ({label})')
    elif files<total:lines.append('  ETA pending a complete timed readback' if running else '  ETA suspended while organizer is idle')
    else:lines.append('  All currently published files verified')
    pacing=root/'pace.sqlite'
    if pacing.exists() and running:
        with connect(pacing) as db:
            if db.execute("select 1 from sqlite_master where name='operations'").fetchone():
                latest=db.execute('select next_workers,next_tps,resume_at from operations order by rowid desc limit 1').fetchone()
                limits=db.execute("select count(*) from operations where status='throttle' and at>=?",(log.stat().st_ctime if log else 0,)).fetchone()[0]
                if latest:
                    workers,tps,resume=latest
                    delay=max(0,int(resume-time.time()+0.99))
                    wait=f'   Backoff {delay}s' if delay else ''
                    lines.append(color(93 if delay else 96,f'  Organizer   {workers} transfers   {tps} HTTP/s cap   {limits} throttled ops'+wait))
    detail=['  Capture month    Items verified / published']
    for month in sorted(months):
        detail.append(bar(month,done.get(month,0),months[month],92 if done.get(month)==months[month] else 96))
    return lines,detail

def lead(state,upcoming,num,current,amount,read):
    prepared=0
    enabled=busy(state/'ahead.lock')
    for f in upcoming.glob('part-???.json'):
        part=read(f)
        prepared+=len(part['assets'])
        amount+=sum(x['Size'] for x in part['files'].values())
    note=f'{prepared:,} in Photos-{num+1:03}'
    if not enabled:note+=' (idle)'
    elif not prepared:
        if (upcoming/'selection.json').exists():note+=' (packing)'
        else:
            log=max(state.glob('ahead-*.log'),key=lambda p:p.stat().st_ctime,default=None)
            if log:
                with log.open('rb') as stream:
                    stream.seek(max(0,log.stat().st_size-2048))
                    if f'Staging ahead {num+1}\n' in stream.read().decode(errors='replace').replace('\r',''):
                        note+=' (selecting)'
    return f'  Staged ahead   {current+prepared:,} items / {amount/1e9:.2f} GB   {current:,} here + {note}'
