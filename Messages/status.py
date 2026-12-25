"""Read-only progress. Count physical copies, unique objects and linked records separately."""
from pathlib import Path
import sqlite3,sys,time,os
from contextlib import closing
root=Path(__file__).resolve().parents[1]/'state/messages/vault'

def counters():
    with closing(sqlite3.connect((root/'verified.sqlite').as_uri()+'?mode=ro',uri=True,timeout=15)) as c:
        c.execute('attach ? as inventory',((root/'vault.sqlite').as_uri()+'?mode=ro',))
        c.execute('pragma query_only=on')
        c.execute('begin')
        total,size=c.execute('select count(*),coalesce(sum(bytes),0) from physical').fetchone()
        copies,moved=c.execute('select count(*),coalesce(sum(bytes),0) from copies join objects using(hash)').fetchone()
        unique,stored,good,review=c.execute("select count(*),coalesce(sum(bytes),0),count(case when decode='ok' then 1 end),count(case when decode is not null and decode!='ok' then 1 end) from objects").fetchone()
        failed=c.execute('select count(*) from errors').fetchone()[0]
        return dict(total=total,size=size,copies=copies,moved=moved,unique=unique,stored=stored,
                    good=good,review=review,failed=failed,waiting=unique-good-review)

def show():
    r=counters()
    print('FILEKIT   /   MESSAGES   /   LOCAL ONLY     '+time.strftime('%H:%M:%S'))
    print(f"Physical files discovered    {r['total']:,}    {r['size']/1e9:.2f} GB")
    print(f"SHA-256 compared             {r['copies']:,}    {r['moved']/1e9:.2f} GB")
    print(f"Unique files stored          {r['unique']:,}    {r['stored']/1e9:.2f} GB")
    print(f"Duplicate copies avoided     {r['copies']-r['unique']:,}    {(r['moved']-r['stored'])/1e9:.2f} GB")
    print(f"Decode passed {r['good']:,}    Pending {r['waiting']:,}    Review {r['review']:,}    Read errors {r['failed']:,}")
    print('Counts grow during discovery. This monitor never changes the backup.')
    if (root/'pause.txt').exists():print('Pause requested')
    logs=sorted(root.glob('run-*.err'))
    if logs and logs[-1].stat().st_size:print('Review worker diagnostics in',logs[-1].name)

if __name__=='__main__':
    while True:
        if '--once' not in sys.argv:os.system('cls')
        show()
        if '--once' in sys.argv:break
        time.sleep(15)
