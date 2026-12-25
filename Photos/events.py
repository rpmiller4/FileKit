"""Private archive telemetry. No credentials or URLs."""
from pathlib import Path
import sys, sqlite3, time, json
root=Path(sys.argv[1])
with sqlite3.connect(root/'telemetry.sqlite',timeout=30) as db:
    db.execute('CREATE TABLE IF NOT EXISTS events(at REAL,batch INTEGER,phase TEXT,item TEXT,seconds REAL,bytes INTEGER,status TEXT,workers INTEGER,delay REAL)')
    if len(sys.argv)>2:
        phase,batch,elapsed,size,status,workers,wait=sys.argv[2:9]
        rate='tps='+str(int(sys.argv[9])) if len(sys.argv)>9 else ''
        db.execute('INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?)',(time.time(),batch,phase,rate,elapsed,size,status,workers,wait))
    else:
        staged=checked=0
        for f in root.glob('part-???.json'):
            n=len(json.loads(f.read_text(encoding='utf8'))['assets'])
            staged+=n
            if f.with_suffix('.checked.json').exists(): checked+=n
        print(f'Staged {staged} | Drive receipts {checked}')
        for row in db.execute('SELECT phase,status,count(*),round(sum(bytes)/1000000,2),round(sum(seconds),1),round(sum(delay),1) FROM events GROUP BY phase,status'):
            print('%s | %s | %d events | %.2f MB | %.1f worker seconds | %.1fs backoff'%row)
        plan=root/'selection.json'
        if plan.exists():
            records=json.loads(plan.read_text(encoding='utf8'))
            total=sum(x['size'] for a in records['assets'] for x in a['parts'].values())
            complete=sum(x['Size'] for p in root.glob('part-???.checked.json') for x in json.loads(p.read_text())['Files'].values())
            first=db.execute("SELECT min(at-seconds) FROM events WHERE phase IN ('listing','copy')").fetchone()[0]
            if first and complete:
                rate=complete/max(1,time.time()-first)
                print(f'Validated {complete/1e9:.2f} GB | effective {rate/1e6:.2f} MB/s since first Drive check')
                if checked<len(records['assets']):
                    print(f'Approximate remaining {max(0,total-complete)/rate/60:.1f} minutes including readback, assuming similar throughput')
        forecasts=root/'estimates.jsonl'
        if forecasts.exists():
            import datetime
            history=[json.loads(row) for row in forecasts.read_text().splitlines() if row]
            if history and history[-1]['eta']==0:
                finish=datetime.datetime.fromisoformat(history[-1]['timing'])
                errors=[abs((finish-datetime.datetime.fromisoformat(row['timing'])).total_seconds()-row['eta']) for row in history if row['eta']]
                if errors: print(f'Mean absolute forecast error {sum(errors)/len(errors):.1f}s')
