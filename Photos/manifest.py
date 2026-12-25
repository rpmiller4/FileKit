"""FileKit SQLite inventory. Local transactions and immutable Drive snapshots."""
from pathlib import Path
import runpy
import contextlib
import hashlib
import json
import re
import sqlite3
import subprocess
import sys
import time
import uuid

home = Path(__file__).resolve().parents[1]
state = home / 'state/photos'
dbfile = state / 'library.sqlite'

def load(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))

def digest(data):
    return hashlib.sha256(data).hexdigest()

def bucket(dest):
    return state / digest(dest.encode())[:16]

def check(ok, reason):
    if not ok:
        raise ValueError(reason)

schema = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS scans(
 run TEXT PRIMARY KEY, account_key TEXT NOT NULL, pilot TEXT NOT NULL, items INTEGER NOT NULL,
 indexed_scope TEXT NOT NULL, created_utc TEXT NOT NULL, verified INTEGER NOT NULL, last_receipt TEXT);
CREATE TABLE IF NOT EXISTS reported_counts(
 as_of TEXT, photos INTEGER, videos INTEGER, source TEXT, hidden TEXT, shared TEXT, special TEXT,
 PRIMARY KEY(as_of,photos,videos));
CREATE TABLE IF NOT EXISTS assets(
 account_key TEXT, asset_key TEXT, PRIMARY KEY(account_key,asset_key));
CREATE TABLE IF NOT EXISTS inventory(
 run TEXT REFERENCES scans(run), position INTEGER, account_key TEXT, asset_key TEXT,
 captured TEXT NOT NULL, source_name TEXT, kind TEXT NOT NULL, batch TEXT, status TEXT NOT NULL,
 verified_utc TEXT, PRIMARY KEY(run,asset_key), UNIQUE(run,position),
 FOREIGN KEY(account_key,asset_key) REFERENCES assets(account_key,asset_key));
CREATE INDEX IF NOT EXISTS date_range ON inventory(run,captured);
CREATE INDEX IF NOT EXISTS incomplete ON inventory(run,status,batch);
CREATE TABLE IF NOT EXISTS payloads(
 sha256 TEXT PRIMARY KEY, bytes INTEGER NOT NULL CHECK(bytes>0));
CREATE TABLE IF NOT EXISTS objects(
 path TEXT PRIMARY KEY, sha256 TEXT NOT NULL, bytes INTEGER NOT NULL, checked_utc TEXT);
CREATE TABLE IF NOT EXISTS components(
 run TEXT, asset_key TEXT, role TEXT, filename TEXT NOT NULL, apple_version_key TEXT,
 sha256 TEXT REFERENCES payloads(sha256), drive_path TEXT REFERENCES objects(path), zip_member TEXT,
 PRIMARY KEY(run,asset_key,role),FOREIGN KEY(run,asset_key) REFERENCES inventory(run,asset_key));
CREATE INDEX IF NOT EXISTS dedup ON components(sha256);
CREATE INDEX IF NOT EXISTS source_versions ON components(apple_version_key);
CREATE TABLE IF NOT EXISTS receipts(
 run TEXT REFERENCES scans(run), batch TEXT, checked_utc TEXT, file_count INTEGER, bytes INTEGER,
 PRIMARY KEY(run,batch,checked_utc));
CREATE VIEW IF NOT EXISTS day_completion AS
 SELECT run,substr(captured,1,10) AS capture_day,count(*) AS items,
 sum(status='verified') AS verified,sum(kind='video') AS videos,
 sum(kind='live') AS live_photos FROM inventory GROUP BY run,capture_day;
PRAGMA user_version=1;
"""

def inventory(c, root, cfg):
    p = load(root/'selection.json')
    check(p['settings']==cfg,'Archive settings changed')
    run, pilot, owner=cfg['destination'],cfg['pilot'],p['account']
    expected=len(p['assets'])
    if 'reportedByApple' in p:
        c.execute('CREATE TABLE IF NOT EXISTS library_observations(run TEXT PRIMARY KEY, main_items INTEGER NOT NULL)')
        c.execute('INSERT OR IGNORE INTO library_observations VALUES(?,?)',(run,p['reportedByApple']))
    previous=c.execute('SELECT account_key,items FROM scans WHERE run=?',(run,)).fetchone()
    check(previous in (None,(owner,expected)),'Archive identity conflict')
    c.execute("INSERT OR IGNORE INTO scans VALUES(?,?,?,?,?,datetime('now'),0,NULL)",
              (run,owner,pilot,expected,'selected primary library sample; full coverage unknown'))
    count_file=state/'library-counts.local.json'
    if count_file.exists():
        r=load(count_file)
        c.execute('INSERT OR IGNORE INTO reported_counts VALUES(?,?,?,?,?,?,?)',
                  [r[k] for k in ('asOf','photos','videos','source','hidden','shared','special')])
    def store_object(path,entry,verified):
        check(re.fullmatch('[0-9a-f]{64}',entry['Sha256']) and entry['Size']>0,'Invalid object')
        row=(path,entry['Sha256'],entry['Size'],verified)
        c.execute('INSERT OR IGNORE INTO objects VALUES(?,?,?,?)',row)
        check(c.execute('SELECT sha256,bytes FROM objects WHERE path=?',(path,)).fetchone()==row[1:3],'Cloud object conflict')
        if verified:
            c.execute('UPDATE objects SET checked_utc=? WHERE path=? AND checked_utc IS NULL',(verified,path))
    proof=load(max(bucket(pilot).glob('complete-*.json')))
    for path,entry in proof['Files'].items():
        store_object(pilot+'/'+path,entry,proof['CheckedUtc'])
    sealed={}
    for file in sorted(root.glob('part-???.json')):
        m=load(file)
        checkfile=file.with_suffix('.checked.json')
        stamp=None
        if checkfile.exists():
            stamp=load(checkfile)
            check(stamp['Files']==m['files'],'Receipt mismatch')
            stamp=stamp['CheckedUtc']
            c.execute('INSERT OR IGNORE INTO receipts VALUES(?,?,?,?,?)',
                      (run,file.stem,stamp,len(m['files']),sum(f['Size'] for f in m['files'].values())))
        for name,obj in m['files'].items():
            store_object(run+'/'+file.stem+'/'+name,obj,stamp)
        for item in m['assets']:
            check(item['id'] not in sealed,'Duplicate asset')
            sealed[item['id']]=(file.stem,item,stamp)
    completed=0
    for pos,item in enumerate(p['assets'],1):
        uid=item['id']
        kind='video' if item['video'] else 'live' if 'motion' in item['parts'] else 'photo'
        tag,record,stamp=sealed.get(uid,(None,None,None))
        status='verified' if stamp else 'staged' if record else 'waiting'
        completed+=bool(stamp)
        c.execute('INSERT OR IGNORE INTO assets VALUES(?,?)',(owner,uid))
        c.execute("""INSERT INTO inventory VALUES(?,?,?,?,?,?,?,?,?,?)
          ON CONFLICT(run,asset_key) DO UPDATE SET batch=excluded.batch,status=excluded.status,verified_utc=excluded.verified_utc
          WHERE inventory.batch IS NOT excluded.batch OR inventory.status IS NOT excluded.status
             OR inventory.verified_utc IS NOT excluded.verified_utc""",
          (run,pos,owner,uid,item['created'],item['filename'],kind,tag,status,stamp))
        if record:
            for role,f in record['files'].items():
                c.execute('INSERT OR IGNORE INTO payloads VALUES(?,?)',(f['sha256'],f['size']))
                values=(run,uid,role,f['name'],f.get('source'),f['sha256'],f['path'],f['member'])
                c.execute('INSERT OR IGNORE INTO components VALUES(?,?,?,?,?,?,?,?)',values)
                check(c.execute('SELECT * FROM components WHERE run=? AND asset_key=? AND role=?',values[:3]).fetchone()==values,'Version conflict')
    check(c.execute('SELECT count(*) FROM inventory WHERE run=?',(run,)).fetchone()[0]==expected,'Selection mismatch')
    latest=c.execute('SELECT max(checked_utc) FROM receipts WHERE run=?',(run,)).fetchone()[0]
    c.execute('UPDATE scans SET verified=?,last_receipt=? WHERE run=? AND (verified!=? OR last_receipt IS NOT ?)',(completed,latest,run,completed,latest))
    check(not c.execute('PRAGMA foreign_key_check').fetchall(),'Orphaned references')
    print(f'Local SQLite | {completed}/{expected} verified | {len(sealed)} staged')
    return completed==expected

def health(c):
    check(c.execute('PRAGMA integrity_check').fetchall()==[('ok',)],'SQLite integrity check failed')
    check(not c.execute('PRAGMA foreign_key_check').fetchall(),'SQLite foreign key failure')

def cloud(*args):
    for attempt in range(5):
        result=subprocess.run(['rclone',*args,'--timeout','90s','--retries','1','--low-level-retries','2'],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        if result.returncode==0:
            return result.stdout
        if attempt==4 or not re.search(rb'429|rateLimit|timeout|timed out|temporarily',result.stderr,re.I):
            raise RuntimeError('Drive operation failed: '+args[0])
        time.sleep(2**(attempt+1))

def publish(c,cfg,root):
    check(next(root.glob('complete-*.json'),None) and next(root.glob('audit-*.json'),None),'Final readback and audit required')
    proof=load(max(root.glob('complete-*.json')))
    audit=load(max(root.glob('audit-*.json')))
    parts=[(p.stem,load(p)) for p in sorted(root.glob('part-???.json'))]
    check(proof['Files']=={tag+'/'+name:o for tag,p in parts for name,o in p['files'].items()},
          'Final receipt disagrees with inventory')
    check(audit['assets']==[a for _,p in parts for a in p['assets']] and not audit['review'],
          'Audit mismatch or pairs awaiting review')
    run=cfg['destination']
    with c:
        c.execute('''CREATE TABLE IF NOT EXISTS unpaired_renditions(
            run TEXT,asset_key TEXT,sha256 TEXT REFERENCES payloads(sha256),frames INTEGER,
            duration_us INTEGER,mean_pixel_difference REAL,PRIMARY KEY(run,asset_key),
            FOREIGN KEY(run,asset_key) REFERENCES inventory(run,asset_key))''')
        for r in audit.get('renditions',[]):
            ref=c.execute("SELECT sha256 FROM components WHERE run=? AND asset_key=? AND role='editedMotion'",
                          (run,r['asset'])).fetchone()
            check(ref==(r['sha256'],),'Unmatched rendition record')
            c.execute('INSERT OR IGNORE INTO unpaired_renditions VALUES(?,?,?,?,?,?)',
                      (run,r['asset'],r['sha256'],r['frames'],r['durationUs'],r['meanPixelDifference']))
    check(re.fullmatch(r'[\w-]+:FileKit-Photos/[\w-]+',run),'Dedicated remote required')
    remote=run.split(':')[0]+':'
    check(any(row.split()[:2]==[remote,'drive'] for row in cloud('listremotes','--long').decode().splitlines()),'Expected Drive')
    folder=remote+'FileKit-Photos/Manifests/'+run.split('/')[-1]
    tmp=state/('snapshot-'+uuid.uuid4().hex+'.tmp')
    with contextlib.closing(sqlite3.connect(':memory:')) as dest:
        c.backup(dest)
        health(dest)
        data=dest.serialize()
    h=digest(data)
    path=state/('FileKit-'+h+'.sqlite')
    if not path.exists():
        with tmp.open("xb") as out: out.write(data)
        tmp.rename(path)
    else:check(digest(path.read_bytes())==h,'Snapshot conflict')
    cloud('mkdir',folder)
    def lookup():
        rows=[x for x in json.loads(cloud('lsjson',folder,'--files-only','--hash','--hash-type','sha256')) if x['Name']==path.name]
        check(len(rows)<=1,'Duplicate manifest path')
        if rows:check(rows[0]['Size']==len(data) and rows[0]['Hashes']['sha256']==h,'Remote snapshot conflict')
        return bool(rows)
    if not lookup():
        cloud('copyto',str(path),folder+'/'+path.name,'--immutable','--ignore-existing')
    check(lookup(),'Missing snapshot')
    check(digest(cloud('cat',folder+'/'+path.name))==h,'Snapshot readback mismatch')
    marker=root/'published.json'
    if not marker.exists():
        tmp=marker.with_suffix('.'+uuid.uuid4().hex+'.tmp')
        tmp.write_text(json.dumps(dict(path=folder+'/'+path.name,sha256=h)),encoding='utf8')
        tmp.rename(marker)
    print('Drive manifest verified',folder+'/'+path.name)
    print('SHA-256',h)

if __name__=='__main__':
    cfg=runpy.run_path(str(home/'Photos/volume.py'))['cfg']
    root=bucket(cfg['destination'])
    with contextlib.closing(sqlite3.connect(dbfile,timeout=30)) as c:
        if c.execute('PRAGMA user_version').fetchone()[0]==0:c.executescript(schema)
        check(c.execute('PRAGMA user_version').fetchone()[0]==1,'Unknown manifest version')
        with c:
            c.execute('PRAGMA foreign_keys=ON')
            c.execute('BEGIN IMMEDIATE')
            done=inventory(c,root,cfg)
        health(c)
        if '--publish' in sys.argv:
            check(done,'Verification incomplete')
            publish(c,cfg,root)
            policy=home/'buffer.local.json'
            if policy.exists() and load(policy).get('releaseAfterPublication') is True:
                try:
                    runpy.run_path(str(home/'Photos/buffer.py'))['process'](cfg['destination'],True)
                except Exception as exc:
                    print('Buffer cleanup incomplete. Check receipts and retry with buffer.py.',type(exc).__name__,file=sys.stderr)
