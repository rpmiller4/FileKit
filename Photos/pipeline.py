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

if __name__=='__main__':
    m=runpy.run_path(str(Path(__file__).with_name('ahead.py')))
    roots=[m['folder'](i) for i in range(1,1000) if (m['folder'](i)/'published.json').is_file()][-5:]
    t=recent(roots)
    print(len(roots),'published photo folders')
    print(line(t))
    print({k:round(v,1) for k,v in t.items()})
