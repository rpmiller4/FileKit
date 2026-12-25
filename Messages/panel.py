"""Read-only combined monitor. No media access or worker control."""
from pathlib import Path
import sqlite3,time
from contextlib import closing

def snapshot(root):
    ledger=root/'verified.sqlite'
    with closing(sqlite3.connect(ledger.as_uri()+'?mode=ro',uri=True,timeout=.2)) as c:
        c.execute('attach ? as idx',((root/'vault.sqlite').as_uri()+'?mode=ro',))
        c.execute('pragma query_only=on')
        c.execute('begin')
        total,size=c.execute('select count(*),coalesce(sum(bytes),0) from physical').fetchone()
        copies,moved=c.execute('select count(*),coalesce(sum(bytes),0) from copies join objects using(hash)').fetchone()
        unique,stored,first,good,review,decoded=c.execute("""select count(*),coalesce(sum(bytes),0),min(checked),
            count(case when decode='ok' then 1 end),count(case when decode is not null and decode!='ok' then 1 end),
            coalesce(sum(case when decode is not null then bytes end),0) from objects""").fetchone()
        errors=c.execute('select count(*) from errors').fetchone()[0]
        # Same file ID and length across snapshots is a forecasting hint only.
        # Every source still passes through the SHA-256 comparison.
        future=c.execute("""select coalesce(sum(bytes),0) from (
            select p.bytes from physical p left join copies c using(device,version,fileid)
            group by p.device,p.fileid,p.bytes having count(c.hash)=0)""").fetchone()[0]
    return dict(total=total,size=size,copies=copies,moved=moved,unique=unique,stored=stored,
                first=first,good=good,review=review,decoded=decoded,errors=errors,future=future,
                paused=(root/'pause.txt').exists(),last=ledger.stat().st_mtime)

def estimate(r,now):
    age=max(0,now-r['first']) if r['first'] else 0
    copied=r['copies']==r['total'] and r['total']>0
    finished=copied and r['unique']==r['good']+r['review']
    state=('Complete with flags' if r['review'] or r['errors'] else 'Complete') if finished else (
        'Paused' if r['paused'] else 'Checking inventory' if not r['total'] else
        'No recent checkpoint' if now-r['last']>600 else 'Read errors' if r['errors'] else 'Local')
    up=r['moved']/age if age else 0
    down=r['decoded']/age if age else 0
    pending=max(0,r['stored']-r['decoded'])+r['future']
    copy_eta=0 if copied else max(0,r['size']-r['moved'])/up if up and age>=60 else None
    decode_eta=0 if finished else pending/down if down and age>=60 else None
    if not finished and state!='Local':
        if not copied:copy_eta=None
        decode_eta=None
    eta=max(copy_eta,decode_eta) if None not in (copy_eta,decode_eta) else None
    return state,up,down,copy_eta,decode_eta,eta

def duration(sec):
    if sec is None:return 'pending'
    if not sec:return 'done'
    mins=max(1,round(sec/60))
    return f'~{mins//60}h {mins%60:02}m' if mins>=60 else f'~{mins}m'

def render(r,now,bar,color):
    state,up,down,ce,de,eta=estimate(r,now)
    unique,good,review=r['unique'],r['good'],r['review']
    flags=review+r['errors']
    dup=r['copies']-unique
    saved=(r['moved']-r['stored'])/1e9
    title=color(96,'  iMAZING   /   Messages')+f'   {state}   ETA {duration(eta)}'
    if flags:title+=color(93,f'   {flags:,} flagged')
    copy=bar('SHA-256',r['copies'],r['total'],95)
    rate=f'  Copy {up/1e6:.1f} MB/s   ETA {duration(ce)}   {dup:,} duplicates   {saved:.2f} GB saved'
    decode=f'  Decode {down/1e6:.2f} MB/s   ETA {duration(de)}   {good:,} passed   {unique-good-review:,} waiting'
    summary=[title,copy,rate,decode]
    detail=[title,'',copy,rate,
        f"  Source data   {r['moved']/1e9:.2f} / {r['size']/1e9:.2f} GB compared",
        f"  Unique files  {unique:,}   {r['stored']/1e9:.2f} GB stored locally",'',
        bar('Decoded',good+review,unique,92),decode,
        f"  Checked {r['decoded']/1e9:.2f} GB   {review:,} need review   {r['errors']:,} read errors",'',
        '  Decode total grows as new unique files arrive.',
        '  Rates average bytes since the first recorded copy, including pauses.',
        '  ETA uses the slower stage and estimates unseen unique bytes by file ID',
        '  and size. Video mix can shift the forecast. Only hashes decide duplicates.']
    return summary,detail

def panel(root,bar,color):
    if not (root/'verified.sqlite').exists():return [],[]
    try:
        now=time.time()
        cache=getattr(panel,'cache',None)
        if not cache or cache[0]!=root or now-cache[1]>=15:
            cache=panel.cache=(root,now,snapshot(root))
        return render(cache[2],now,bar,color)
    except (OSError,sqlite3.Error):
        message=['  iMAZING   Waiting for local verification records']
        return message,message
