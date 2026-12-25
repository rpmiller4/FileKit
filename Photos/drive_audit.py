"""Offline Drive support report. Never infer contractual downtime from rclone."""
import csv, hashlib, io, json, re, sqlite3, sys, zipfile
from collections import Counter, deque
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

UTC=timezone.utc
state=Path(__file__).resolve().parents[1]/'state/photos'
url='https://workspace.google.com/terms/sla/'
fields=('listing','mkdir','copy','readback')

def require(ok,msg):
    if not ok: raise ValueError(msg)

def month_bounds(month):
    a=datetime.strptime(month,'%Y-%m').replace(tzinfo=UTC)
    b=datetime(a.year+(a.month==12),a.month%12+1,1,tzinfo=UTC)
    return int(a.timestamp()),int(b.timestamp())

def assess(month,contract,now):
    lo,hi=month_bounds(month)
    minutes=(hi-lo)//60
    result=['Workspace reference only | '+url,
            f'{month} UTC | {minutes} minutes | 99.9% target | {minutes/1000:.2f} minutes budget']
    if not contract or contract.get('workspaceDriveCovered') is not True:
        return result+['UNDETERMINED | No confirmed applicable Workspace Drive SLA.']
    require(contract.get('month')==month and contract.get('utcBoundaryConfirmed') is True and
            str(contract.get('agreementReference') or '').strip(),'Check agreement, month and UTC boundaries')
    qualified=set()
    for row in contract['intervals']:
        require(row.get('qualifyingWebDowntimeConfirmed') is True and str(row.get('evidenceReference') or '').strip(),
                'Qualifying domain web downtime and a source are required')
        start,end=[int(datetime.strptime(row[k],'%Y-%m-%dT%H:%MZ').replace(tzinfo=UTC).timestamp()) for k in ('start','end')]
        require(start<end<=now,'Invalid or future interval')
        require(start<hi and end>lo,'Interval outside report month')
        qualified.update(range(max(lo,start),min(hi,end),60))
    lost=len(qualified)
    result.append(f'{lost} documented qualifying minutes after merging overlaps')
    if lost*1000>minutes:
        return result+[f'BELOW TARGET on supplied evidence | At most {100*(minutes-lost)/minutes:.6f}% uptime. Check exclusions.']
    if now<hi or contract.get('entireMonthReviewed') is not True:
        return result+['UNDETERMINED | Month or qualifying evidence incomplete.']
    return result+[f'WITHIN TARGET on supplied evidence | {100*(minutes-lost)/minutes:.6f}%']

def stamp(t):
    return datetime.fromtimestamp(t,UTC).isoformat(timespec='milliseconds').replace('+00:00','Z')

def attempts(folder,month,now):
    lo,hi=month_bounds(month)
    for path in sorted(folder.glob('*/telemetry.sqlite')):
        if not re.fullmatch('[0-9a-f]{16}',path.parent.name):continue
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=15)) as db:
            profile='unrecorded'
            for t,b,p,s,status,w,d in db.execute("SELECT at,batch,phase,seconds,status,workers,delay FROM events WHERE (at>=? OR phase='profile') AND at<? AND at<=? ORDER BY at,rowid",(lo,hi,now)):
                if p=='profile':
                    profile=status if status in ('dedicated','default') else 'unrecorded'
                    continue
                if p not in fields and p not in ('backoff','limit'):continue
                if not re.fullmatch(r'ok|throttle|timeout|transient|exit-\d+|retry|userRateLimitExceeded|project-requests-per-minute|rateLimitExceeded|HTTP-429',status):status='other'
                yield (t,'vol-'+path.parent.name,int(b),p,status,round(s,3),int(w),float(d),profile)

def summarize(rows):
    ops=[r for r in rows if r[3] in fields]
    limited=[r for r in ops if r[4]=='throttle']
    window=deque()
    peak=0
    for r in sorted(limited):
        while window and r[0]-window[0]>=60:window.popleft()
        window.append(r[0])
        peak=max(peak,len(window))
    share=f'{100*len(limited)/len(ops):.2f}%' if ops else 'n/a'
    return [f'{len(limited)} of {len(ops)} completed rclone attempts classified as throttled ({share})',
            f'Peak {peak} throttled attempt completions in a rolling 60 seconds',
            f'{sum(r[5] for r in limited):.1f}s in these attempts | {sum(r[7] for r in rows):.1f}s planned retry waits',
            'Throttle counts by phase | '+json.dumps(dict(Counter(r[3] for r in limited)),sort_keys=True)]

def report(month):
    now=datetime.now(UTC)
    source=state/('sla-'+month+'.local.json')
    evidence=source.read_bytes() if source.exists() else None
    rows=sorted(attempts(state,month,now.timestamp()))
    summary=['FileKit Drive audit | generated '+stamp(now.timestamp()),
             *assess(month,json.loads(evidence.decode('utf-8-sig')) if evidence else None,now.timestamp()),
             '',*summarize(rows),'',
             *[f'{label} profile | '+summarize([r for r in rows if r[8]==label])[0] for label in sorted({r[8] for r in rows})],
             'Local observations only. Each rclone command can contain multiple HTTP calls and retries.',
             'Includes archive listing, mkdir, copy and readback. Excludes Apple, standalone tools and snapshot publication.',
             'UTC times approximate command completion based on the PC clock. Elapsed time can include useful work.',
             'Quota consumption, HTTP request counts and contractual downtime cannot be derived from these logs.',
             'Only confirmed qualifying Workspace web downtime is used for SLA calculations.',
             'Check agreement exclusions and eligibility. The published Workspace SLA specifies a 30-day claim window from eligibility.',
             'https://developers.google.com/workspace/drive/api/guides/quotas',
             'https://developers.google.com/terms']
    if evidence:summary.append('Private evidence input SHA-256 '+hashlib.sha256(evidence).hexdigest())
    buf=io.StringIO(newline='')
    writer=csv.writer(buf)
    writer.writerow(['observed_utc','volume_alias','batch','phase','outcome','elapsed_seconds','workers','planned_delay_seconds','profile'])
    for t,*rest in rows:writer.writerow([stamp(t),*rest])
    files={'summary.txt':chr(10).join(summary)+chr(10),'attempts.csv':buf.getvalue()}
    out=state/'drive-audits'
    out.mkdir(exist_ok=True)
    target=out/('Drive-'+month+'-'+now.strftime('%Y%m%dT%H%M%S%fZ')+'.zip')
    with zipfile.ZipFile(target,'x',compression=zipfile.ZIP_DEFLATED) as z:
        for k,v in files.items():z.writestr(k,v)
        z.writestr('SHA256SUMS', ''.join(hashlib.sha256(v.encode()).hexdigest()+'  '+k+chr(10) for k,v in files.items()))
    print(*summary[:9],target,sep=chr(10))

if __name__=='__main__':
    month=sys.argv[1] if len(sys.argv)>1 else datetime.now(UTC).strftime('%Y-%m')
    require(re.fullmatch(r'\d{4}-\d{2}',month),'Expected YYYY-MM')
    report(month)
