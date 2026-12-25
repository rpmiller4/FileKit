"""Recreate the selected logical files from local packages or verified Drive objects."""
from pathlib import Path
import runpy, subprocess, tempfile
import hashlib, json, shutil, sys, zipfile, uuid

def extract(home, number, force_drive=False):
    with tempfile.TemporaryDirectory(dir=home/'state/photos') as folder:
        restore_item(home,number,Path(folder),force_drive)

def restore_item(home, number, cache, force_drive):
    def load(p):return json.loads(p.read_text(encoding="utf-8-sig"))
    def bucket(dest):return home/'state/photos'/hashlib.sha256(dest.encode()).hexdigest()[:16]
    cfg=runpy.run_path(str(home/'Photos/volume.py'))['cfg']
    root=bucket(cfg['destination'])
    if not 1<=number<=cfg['items']: raise ValueError('Invalid item number')
    source=load(root/'selection.json')['assets'][number-1]
    asset=None
    for path in root.glob('part-???.json'):
        for item in load(path)['assets']:
            if item['id']==source['id']:
                if asset is not None:raise ValueError('Duplicate asset')
                asset=item
    if not asset:raise ValueError('Item unavailable')
    restore=root/'restores'/f'{number:04}-{uuid.uuid4().hex}'
    restore.mkdir(parents=True)
    def locate(remote):
        for dest in (cfg['destination'],cfg['pilot']):
            if remote.startswith(dest+'/'):
                ref=bucket(dest)
                local=(ref/remote[len(dest)+1:]).resolve()
                if not local.is_relative_to(ref.resolve()):raise ValueError('Unsafe object path')
                if local.is_file() and not force_drive:return local
                if not (ref/'published.json').exists() and dest!=cfg['pilot']:
                    raise ValueError('Unpublished volume')
                receipt=load(max(ref.glob('complete-*.json')))
                entry=receipt['Files'][remote[len(dest)+1:]]
                target=cache/hashlib.sha256(remote.encode()).hexdigest()
                if not target.exists():
                    runpy.run_path(str(home/'Photos/buffer.py'))['profile']()
                    subprocess.run(['rclone','copyto',remote,str(target),'--immutable','--timeout','90s'],check=True)
                    with target.open('rb') as f:
                        if target.stat().st_size!=entry['Size'] or hashlib.file_digest(f,'sha256').hexdigest()!=entry['Sha256']:
                            raise ValueError('Drive package failed verification')
                return target
        raise ValueError('Bad reference')
    for role,x in asset['files'].items():
        origin=locate(x['path'])
        leaf=x['name']
        if Path(leaf).name!=leaf or ':' in leaf or role not in ('original','motion','edited','editedMotion','alternative','originalXmp','editedXmp','alternativeXmp'):
            raise ValueError('Unsafe name or role')
        if role=='editedMotion' and x.get('format')=='public.mpeg-4':leaf=Path(leaf).with_suffix('.mp4').name
        target=restore/leaf
        if target.exists():raise ValueError('Restore collision')
        if x['member']:
            with zipfile.ZipFile(origin) as z, z.open(x['member']) as inp,target.open('xb') as out:
                shutil.copyfileobj(inp,out)
        else:
            with origin.open('rb') as inp,target.open('xb') as out:
                shutil.copyfileobj(inp,out)
        with target.open('rb') as f:
            if target.stat().st_size!=x['size'] or hashlib.file_digest(f,'sha256').hexdigest()!=x['sha256']:
                raise ValueError('Restored bytes failed verification')
    print(f"Restored and checked {len(asset['files'])} components in {restore}")

if __name__=='__main__':extract(Path(__file__).resolve().parents[1],int(sys.argv[1]),'--from-drive' in sys.argv)
