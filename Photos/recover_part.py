"""One bounded recovery attempt for a sealed, unpublished photo volume."""
import json, os, re, runpy, shutil, struct, subprocess, uuid, zipfile
from pathlib import Path

s=runpy.run_path(str(Path(__file__).with_name('stage.py')))
root,state,load,check,record=[s[k] for k in ('root','state','load','require','record')]
buf=runpy.run_path(str(Path(__file__).with_name('buffer.py')))

def rebuild(source,target,part,fetch):
    bad=[]
    with zipfile.ZipFile(source) as z:
        check(len(z.namelist())==len(set(z.namelist())),'Duplicate members')
        for entry in z.infolist():
            try:
                with z.open(entry) as stream:
                    while stream.read(1024*1024):pass
            except zipfile.BadZipFile:
                bad.append(entry)
    check(len(bad)==1,'Expected exactly one damaged member')
    entry=bad[0]
    matches=[(a['id'],role,f) for a in part['assets'] for role,f in a['files'].items()
             if f.get('member')==entry.filename and role in s['src']['roles']]
    check(len(matches)==1 and entry.compress_type==zipfile.ZIP_STORED and
          0<entry.file_size<64*1024**2,'Ambiguous or unsupported member')
    uid,role,meta=matches[0]
    payload=fetch(uid,role)
    check(len(payload)==entry.file_size==meta['size'] and
          s['hashlib'].sha256(payload).hexdigest()==meta['sha256'],'Source changed')
    with source.open('rb') as src,target.open('xb') as dst:
        src.seek(entry.header_offset+26)
        offset=entry.header_offset+30+sum(struct.unpack('<HH',src.read(4)))
        src.seek(0)
        shutil.copyfileobj(src,dst)
        dst.seek(offset)
        dst.write(payload)
        dst.flush()
        os.fsync(dst.fileno())
    s['validate_zip'](target)
    check(record(target)==part['files'][source.name],'Recovered ZIP differs from sealed manifest')

def fetch(uid,role):
    client,items,objects=s['src']['select']()
    item=next(x for x in items if x['id']==uid)
    meta=item['parts'][role]
    check(meta['size']<64*1024**2,'Unsupported member size')
    _,data=s['media']((0,objects[uid],role,meta,uid[:20]))
    return data

def drive(*args):
    return subprocess.check_output(['rclone',*map(str,args),'--retries','1','--tpslimit','3',
                                    '--tpslimit-burst','1','--timeout','90s'],stderr=subprocess.PIPE)

def listing(folder):
    return json.loads(drive('lsjson',folder,'-R','--files-only','--hash','--hash-type','sha256'))

def diagnose(folder):
    expected={}
    changed=[]
    for manifest in sorted(folder.glob('part-???.json')):
        tag=manifest.stem
        check(re.fullmatch('part-[0-9]{3}',tag),'Invalid part')
        buf['safe'](manifest)
        buf['safe'](folder/tag,True)
        for name,entry in load(manifest)['files'].items():
            check(Path(name).name==name and ':' not in name,'Invalid filename')
            path=folder/tag/name
            buf['safe'](path)
            key=tag+'/'+name
            expected[key]=entry
            actual=record(path)
            if actual!=entry:changed.append((key,actual))
    check(len(changed)<=1,'Multiple local mismatches')
    return expected,changed

def compare(rows,expected,changed):
    seen=set()
    conflict=None
    for row in rows:
        key=row['Path']
        check(key in expected and key not in seen and row.get('ID'),'Unexpected or duplicate Drive object')
        seen.add(key)
        actual={'Size':row['Size'],'Sha256':row['Hashes']['sha256']}
        if actual!=expected[key]:
            check(changed==[(key,actual)],'Unexplained Drive conflict')
            conflict=row
    return conflict

def recover():
    dest=s['cfg']['destination']
    check(os.environ.get('FILEKIT_VOLUME') and re.fullmatch(r'[\w-]+:FileKit-Photos/Photos-[0-9]{3}',dest)
          and (state/'drive-profile.local.json').is_file(),'Dedicated photo profile required')
    buf['profile']()
    check((root/'staged.json').is_file() and (root/'selection.json').is_file() and
          not (root/'published.json').exists() and not any(root.glob('complete-*.json')),'Not a pending volume')
    expected,changed=diagnose(root)
    remote=compare(listing(dest),expected,changed)
    if not changed:
        print('Local hashes intact. Retrying normal verification once.')
        return
    key,damaged=changed[0]
    tag,name=key.split('/')
    check(name==tag+'.zip' and not (root/(tag+'.checked.json')).exists()
          and damaged['Size']==expected[key]['Size'],'Only an unchecked same-size ZIP is eligible')
    token=dest.split('/')[-1]+'-'+tag+'-'+uuid.uuid4().hex
    case=state/'quarantine'/token
    case.mkdir(parents=True)
    check(case.resolve().is_relative_to(state.resolve()) and
          shutil.disk_usage(case).free>s['cfg']['reserveGiB']*2**30+4*damaged['Size'],'Unsafe recovery location or reserve')
    local=root/key
    fixed=case/'replacement.tmp'
    rebuild(local,fixed,load(root/(tag+'.json')),fetch)
    check(record(fixed)==expected[key] and record(local)==damaged,'Package drift')
    q=dest.split(':')[0]+':FileKit-Quarantine/'+token
    s['atomic'](case/'plan.json',dict(path=dest+'/'+key,expected=expected[key],damaged=damaged,remote=remote and remote['ID'],quarantine=q))
    if remote:
        # Only quarantine an exact copy of the same demonstrably damaged bytes.
        audit=case/'drive-copy.zip'
        drive('copyto',dest+'/'+key,audit,'--immutable','--ignore-existing')
        check(record(audit)==damaged,'Drive bytes changed')
        current=compare(listing(dest),expected,changed)
        check(current and current['ID']==remote['ID'],'Drive identity changed')
        drive('moveto',dest+'/'+key,q+'/'+name,'--ignore-existing')
        moved=listing(q)
        check(len(moved)==1 and moved[0]['ID']==remote['ID'] and moved[0]['Path']==name and
              moved[0]['Hashes']['sha256']==damaged['Sha256'] and
              not any(row['Path']==key for row in listing(dest)),'Quarantine verification failed')
    shutil.copyfile(local,case/name)
    check(record(case/name)==damaged and record(local)==damaged and record(fixed)==expected[key],'Recovery drift')
    os.replace(fixed,local)
    check(record(local)==expected[key],'Replacement changed')
    s['atomic'](case/'recovered.json',dict(local=key,sha256=expected[key]['Sha256']))
    print('Restored sealed local ZIP. Normal Drive upload and readback still required.',flush=True)

if __name__=='__main__':recover()
