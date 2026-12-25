"""Pinned icloudpd source adapter. Never persist temporary media URLs."""
from pathlib import Path
import hashlib, logging, json, runpy, itertools, sys, time, os
from collections import Counter
from icloudpd.base import build_filename_cleaner, lp_filename_concatinator
from icloudpd.filename_policies import create_filename_builder
from icloudpd.xmp_sidecar import generate_xmp_file
from pyicloud_ipd.asset_version import calculate_version_filename
from pyicloud_ipd.file_match import FileMatchPolicy
from pyicloud_ipd.item_type import AssetItemType
from pyicloud_ipd.version_size import AssetVersionSize as A, LivePhotoVersionSize as L
from pyicloud_ipd.services import photos
from xml.etree import ElementTree

home=Path(__file__).resolve().parents[1]
state=home/'state/photos'
cfg=runpy.run_path(str(home/'Photos/volume.py'))['cfg']
def key(s): return hashlib.sha256(s.encode()).hexdigest()
root=state/key(cfg['destination'])[:16]
root.mkdir(exist_ok=True,parents=True)
def atomic(path,obj):
    temp=path.with_suffix('.'+str(time.time_ns())+'.tmp')
    with temp.open('x',encoding='utf8') as f:
        json.dump(obj,f,ensure_ascii=False,indent=1)
        f.flush()
        os.fsync(f.fileno())
    if path.exists(): raise FileExistsError('Existing record')
    temp.rename(path)

def require(ok,msg):
    if not ok: raise ValueError(msg)

def login():
    logging.disable(logging.CRITICAL)
    mod=runpy.run_path(str(home/'Renew-Photos.py'))
    acct=json.loads((state/'account.local.json').read_text(encoding='utf-8-sig'))
    folder=(state/acct['cookies']).resolve()
    require(folder.parent==state and folder.is_dir(),'Session folder missing')
    client=mod['Session']('com',acct['email'],lambda:None,cookie_directory=str(folder),http_timeout=cfg['timeoutSeconds'])
    mod['check_access'](client)
    photos.INDEXING_STATE_ATTEMPTS=1
    client.photos.ignore_indexing_state=True
    client.photos.ensure_indexing_checked()
    print('Library indexing incomplete.' if client.photos.indexing_state_ignored else 'Library index ready.',flush=True)
    return client,key(acct['email'].strip().lower())

builder=create_filename_builder(FileMatchPolicy.NAME_ID7,build_filename_cleaner(False))
roles={'original':A.ORIGINAL,'motion':L.ORIGINAL,'edited':A.ADJUSTED,'editedMotion':L.ADJUSTED,'alternative':A.ALTERNATIVE}
def describe(asset):
    versions=asset.versions
    base=builder(asset)
    parts={}
    require(A.ORIGINAL in versions,'Original unavailable')
    for role,v in roles.items():
        if v not in versions: continue
        ver=versions[v]
        if v==L.ADJUSTED and L.ORIGINAL in versions and ver.checksum==versions[L.ORIGINAL].checksum: continue
        name=calculate_version_filename(base,ver,v,lp_filename_concatinator,asset.item_type)
        require(Path(name).name==name and ver.size>0,'Invalid media entry')
        if role in ('edited','alternative','editedMotion'):
            name=Path(name).stem+'-'+role+Path(name).suffix
        if role=='editedMotion' and ver.type=='public.mpeg-4':name=Path(name).with_suffix('.mp4').name
        parts[role]=dict(name=name,size=ver.size,source=key(ver.checksum),format=ver.type)
    return dict(id=key(asset.id),created=asset.created.isoformat(),filename=asset.calculate_filename(),
                video=asset.item_type==AssetItemType.MOVIE,parts=parts)

import sqlite3
from contextlib import closing

def priority(a):
    return (a['created'][:4],sum(f['size'] for f in a['parts'].values()),a['created'],a['id'])

def asset_key(x):
    # Multiple Apple library records can reference one original master.
    return key('CPLAsset:'+x._asset_record['recordName'])

def older(client,user,old):
    db=state/'library.sqlite'
    require(db.is_file(),'No verified inventory')
    with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as con:
        done={x[0] for x in con.execute("SELECT asset_key FROM inventory WHERE account_key=? AND status='verified' AND run!=?",(user,cfg['destination']))}
    require(done,'No prior verified items for this account')
    total=len(client.photos.all)
    window=cfg['window']
    require(0<total and 100<=window<=5000,'Invalid inventory window')
    print('Main library count',total,'prior verified',len(done),flush=True)
    wanted={a['id'] for a in old['assets']} if old else None
    by_asset=not old or old.get('identity')=='CPLAsset'
    found={}
    objects={}
    end=total
    # Revisit the prior boundary window so smaller items cannot strand larger ones.
    number=int(cfg['destination'].rsplit('-',1)[1])
    prior=state/key(cfg['destination'].rsplit('-',1)[0]+f'-{number-1:03}')[:16]
    if number>1:
        previous=json.loads((prior/'selection.json').read_text(encoding='utf8'))
        if not (prior/'published.json').is_file():
            require(os.getenv('FILEKIT_STAGE_AHEAD')==str(number) and (prior/'staged.json').is_file()
                    and previous['account']==user and previous.get('identity')=='CPLAsset'
                    and len(previous['assets'])==cfg['items'],'Previous volume has no verified snapshot')
            # Reserve the sealed predecessor only for this selection. Never mark it verified.
            done.update(a['id'] for a in previous['assets'])
        require(previous['account']==user and all(a['id'] in done for a in previous['assets']),'Prior volume incomplete')
        end=max(0,total-previous.get('resumeDepth',0))
    if old:end=total
    boundary=end
    depths={}
    skipped=set()
    deferred=set()
    video_dates={}
    while True:
        if end<=0:
            if boundary==total: break
            # Exhaustive final pass, including new arrivals and changes behind the cursor.
            end=boundary=total
        start=max(0,end-window)
        album=client.photos.all
        album.offset=start
        for x in itertools.islice(album,end-start):
            master=key(x.id)
            uid=asset_key(x) if by_asset else master
            if master in done or uid in done or (wanted is not None and uid not in wanted):continue
            if x.item_type==AssetItemType.MOVIE:
                deferred.add(uid)
                try: video_dates[uid]=[x.created.isoformat(),x.calculate_filename() or 'Video']
                except Exception: skipped.add((uid,'Video date unavailable'))
                continue
            try:a=describe(x)
            except Exception as exc:
                if old: raise
                skipped.add((uid,type(exc).__name__))
                continue
            if by_asset:
                a['master']=master
                a['id']=uid
            require(uid not in found or found[uid]==a,'Conflicting Apple versions')
            objects[uid]=x
            found[uid]=a
            depths[uid]=total-end
        print('Window',start,end,'eligible',len(found),'deferred videos',len(deferred),'exceptions',len(skipped),flush=True)
        if len(found)>=(len(wanted) if old else cfg['items']):break
        end=start
    if skipped or deferred:
        atomic(root/('deferred-'+str(time.time_ns())+'.json'),dict(errors=sorted(skipped),videos=sorted(deferred),video_dates=video_dates))
    if old:
        items=[found[a['id']] for a in old['assets']]
        require(items==old['assets'],'Selected version changed')
    else:
        # Finish the earliest scanned window before selecting smaller files in a newer one.
        # Otherwise a single large leftover forces a rescan from the beginning every time.
        items=sorted(found.values(),key=lambda a:(depths[a['id']],priority(a)))[:cfg['items']]
        require(items,'No additional eligible photos found. Reconcile gaps and deferred videos.')
        selected={a['id'] for a in items}
        depth=min((depths[i] for i in found if i not in selected),default=total-end)
        atomic(root/'selection.json',dict(settings=cfg,identity='CPLAsset',account=user,assets=items,reportedByApple=total,resumeDepth=max(0,depth)))
    print('Photos selected',len(items),min(x['created'][:10] for x in items),max(x['created'][:10] for x in items),sum(f['size'] for a in items for f in a['parts'].values()),'bytes',flush=True)
    return client,items,objects

def select():
    planfile=root/'selection.json'
    client,user=login()
    n=cfg['items']
    require(n==1000,'This run is limited to 1000 items')
    old=json.loads(planfile.read_text(encoding='utf8')) if planfile.exists() else None
    if old:
        require(old['account']==user and old['settings']==cfg,'Settings or account changed')
    if cfg.get('priority')=='photos-first':return older(client,user,old)
    wanted={x['id'] for x in old['assets']} if old else None
    objects={}
    for x in itertools.islice(client.photos.all,n+500):
        uid=key(x.id)
        if wanted is None or uid in wanted:
            if uid in objects:
                require(describe(objects[uid])==describe(x),'Conflicting Apple versions')
                continue
            objects[uid]=x
        if len(objects)==n: break
    require(len(objects)==n,'Incomplete listing or missing selected assets')
    items=[describe(objects[a['id']]) for a in old['assets']] if old else list(map(describe,objects.values()))
    if old: require(items==old['assets'],'Selected photo/version changed. No automatic replacement.')
    require(any(a['video'] for a in items) and any('motion' in a['parts'] for a in items),'Missing videos or Live Photos')
    if not old: atomic(planfile,dict(account=user,settings=cfg,assets=items))
    print('Selected',len(items),'videos',sum(a['video'] for a in items),Counter(r for a in items for r in a['parts']), 'GB',sum(p['size'] for a in items for p in a['parts'].values())/1e9,flush=True)
    return client,items,objects

if __name__=='__main__':
    try: select()
    except Exception as e:
        sys.exit(type(e).__name__+(': '+str(e) if type(e)==ValueError else ''))
