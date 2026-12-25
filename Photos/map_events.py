"""Local coverage view. Return only phase timestamps, batch numbers and state names."""
import json, sqlite3, sys, time
from pathlib import Path
root=Path(sys.argv[1])
db=root/'telemetry.sqlite'
changes={}
if db.exists():
    with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True) as con:
        for at,b,phase,seconds,status in con.execute("select at,batch,phase,seconds,status from events where batch>0 and phase in ('copy','readback','backoff','sending','checking','stage','missing') order by at"):
            out=changes.setdefault(str(b),[])
            if phase=='stage':
                out.extend([[round((at-seconds)*1000),'progress',1],[round(at*1000),'waiting',1]])
            else:
                if phase in ('copy','readback'):
                    out.append([round((at-seconds)*1000),'progress',4])
                color='missing' if phase=='missing' else 'progress' if status=='ok' else 'stalled'
                out.append([round(at*1000),color,1 if phase=='missing' else 4])
print(json.dumps(changes))
