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
cfg=json.loads((home/'archive.settings.json').read_text(encoding='utf-8-sig'))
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
        parts[role]=dict(name=name,size=ver.size,source=key(ver.checksum),format=ver.type)
    return dict(id=key(asset.id),created=asset.created.isoformat(),filename=asset.calculate_filename(),
                video=asset.item_type==AssetItemType.MOVIE,parts=parts)

def select():
    planfile=root/'selection.json'
    client,user=login()
    n=cfg['items']
    require(n==1000,'This run is limited to 1000 items')
    old=json.loads(planfile.read_text(encoding='utf8')) if planfile.exists() else None
    if old:
        require(old['account']==user and old['settings']==cfg,'Settings or account changed')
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
