"""Compare elapsed pipeline phases without double-counting concurrent downloads."""
import runpy,sqlite3,sys
from pathlib import Path
from contextlib import closing

def union(intervals):
    end=total=0
    for start,stop in sorted(intervals):
        total+=max(0,stop-max(start,end))
        end=max(stop,end)
    return total

def summarize(db):
    rows=db.execute("select phase,at,seconds,bytes,status from events").fetchall()
    def busy(*names):
        return union((at-sec,at) for phase,at,sec,_,_ in rows if phase in names)
    def size(name):
        return sum(n for phase,_,_,n,status in rows if phase==name and status=='ok')/1e6
    result={name:busy(name) for name in ('inventory','download','stage','copy','readback','listing','verified')}
    result.update(sourceMB=size('download'),driveMB=size('copy'),
                  apple429=sum(p=='download' and s=='http-429' for p,_,_,_,s in rows),
                  driveLimits=sum(p=='limit' for p,_,_,_,s in rows))
    return result

def recent(roots):
    totals={}
    for root in roots:
        with closing(sqlite3.connect((root/'telemetry.sqlite').as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
            for k,v in summarize(db).items():totals[k]=totals.get(k,0)+v
    return totals

def line(t):
    if not t.get('copy') or not t.get('download'):return ''
    return (f"  Recent MB/s   iCloud {t['sourceMB']/t['download']:.1f}   Stage {t['driveMB']/max(1,t['stage']):.1f}"
            f"   Drive up {t['driveMB']/t['copy']:.1f}   Read {t['driveMB']/max(1,t['readback']):.1f}")

def staging(db):
    # Compare only sealed batches. Never include the active part in either numerator.
    rows=db.execute("""select phase,at,seconds,bytes,status,workers from events
        where batch in (select batch from events where phase='stage' and status='ok')
        and phase in ('stage','download','seal')""").fetchall()
    def elapsed(name):
        return union((at-sec,at) for phase,at,sec,_,_,_ in rows if phase==name)
    def size(name):
        return sum(n for phase,_,_,n,status,_ in rows if phase==name and status=='ok')/1e6
    return dict(parts=sum(p=='stage' for p,*_ in rows),download=elapsed('download'),
                stage=elapsed('stage'),seal=elapsed('seal'),sourceMB=size('download'),packageMB=size('stage'),
                retries=sum(p=='download' and s!='ok' for p,_,_,_,s,_ in rows),
                apple429=sum(s=='http-429' for _,_,_,_,s,_ in rows),
                peak=max((w for p,_,_,_,_,w in rows if p=='download'),default=0))

def compare_stage(roots):
    total={}
    for root in roots:
        with closing(sqlite3.connect((root/'telemetry.sqlite').as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
            for k,v in staging(db).items():
                total[k]=max(total.get(k,0),v) if k=='peak' else total.get(k,0)+v
    if total.get('stage') and total.get('download'):
        total.update(downloadMBps=total['sourceMB']/total['download'],stagedMBps=total['packageMB']/total['stage'])
    return total

def live(root,connect,num):
    if not (root/'telemetry.sqlite').exists():return ''
    with connect(root/'telemetry.sqlite') as db:
        if not db.execute("select 1 from events where phase='pipeline'").fetchone():return ''
        latest=db.execute("select workers from events where phase='download' order by rowid desc limit 1").fetchone()
        failures,limits=db.execute("select count(*),count(case when status='http-429' then 1 end) from events where phase='download' and status!='ok'").fetchone()
        data=staging(db)
    label=f'  iCloud {num:03}'
    if not latest:return label+'   Preparing first downloads'
    speed=f"{data['packageMB']/data['stage']:.1f} MB/s staged" if data['stage'] else 'First batch'
    return f"{label}   {latest[0]} slots   {speed}   {failures} errors / {limits} limits"

if __name__=='__main__':
    m=runpy.run_path(str(Path(__file__).with_name('ahead.py')))
    roots=[m['folder'](i) for i in range(1,1000) if (m['folder'](i)/'published.json').is_file()][-5:]
    t=recent(roots)
    print(len(roots),'published photo folders')
    print(line(t))
    print({k:round(v,1) for k,v in t.items()})

    if len(sys.argv)>1:
        for arg in sys.argv[1:]:
            start,end=map(int,arg.split('-'))
            if not 1<=start<=end<=999:raise ValueError('Use a folder range such as 1-5')
            selected=[m['folder'](i) for i in range(start,end+1)]
            if any(not (p/'telemetry.sqlite').is_file() for p in selected):
                print(arg,'Missing telemetry for one or more folders')
                continue
            print(arg,{k:round(v,2) for k,v in compare_stage(selected).items()})
