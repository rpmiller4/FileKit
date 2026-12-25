"""Reconcile each logical asset against the ZIP indexes and verified pilot references."""
from pathlib import Path
import runpy, subprocess
from collections import Counter
from xml.etree import ElementTree
import hashlib, json, re, sys, zipfile, sqlite3, time, csv

home=Path(__file__).resolve().parents[1]
settings=runpy.run_path(str(home/'Photos/volume.py'))['cfg']
state=home/'state/photos'
def folder(dest): return state/hashlib.sha256(dest.encode()).hexdigest()[:16]
root=folder(settings['destination'])
pilot=folder(settings['pilot'])
def load(f): return json.loads(f.read_text(encoding='utf-8-sig'))
def ensure(ok,msg):
    if not ok: raise ValueError(msg)
uuid=re.compile(rb'[0-9A-Fa-f]{8}-(?:[0-9A-Fa-f]{4}-){3}[0-9A-Fa-f]{12}')
def inspect(stream,meta,live):
    h=hashlib.sha256()
    ids=set()
    tail=b''
    n=0
    xmp=meta['name'].endswith('.xmp')
    xml=bytearray()
    while data:=stream.read(1024**2):
        h.update(data)
        n+=len(data)
        if xmp: xml.extend(data)
        if live:
            combined=tail+data
            ids.update(x.lower() for x in uuid.findall(combined))
            tail=combined[-35:]
    ensure(h.hexdigest()==meta['sha256'] and n==meta['size'],'Member checksum or length mismatch')
    if xmp: ensure(ElementTree.fromstring(xml).find('{http://www.w3.org/1999/02/22-rdf-syntax-ns#}RDF') is not None,'Unexpected sidecar root')
    return ids

def rendition_candidate(refs,ids):
    if not {'original','motion','edited','editedMotion'} <= refs.keys():return False
    def keys(k):return ids[refs[k]['sha256']]
    return (refs['editedMotion'].get('format')=='public.mpeg-4'
            and refs['edited'].get('format')=='public.jpeg'
            and not keys('editedMotion')
            and len(keys('original'))==1 and keys('original')==keys('edited')==keys('motion'))

def bounce_candidate(refs,ids):
    if not {'original','motion','edited','editedMotion'} <= refs.keys():return False
    def keys(k):return ids[refs[k]['sha256']]
    return (refs['editedMotion'].get('format')=='com.apple.quicktime-movie'
            and refs['edited'].get('format')=='public.jpeg'
            and not keys('editedMotion') and not keys('edited')
            and len(keys('motion'))==1 and keys('motion')<=keys('original'))

def verify_rendition(refs,bounce=False):
    prefix=settings['destination']+'/'
    entries={}
    for k in ('edited','motion','editedMotion'):
        entry=refs[k]
        if not entry['path'].startswith(prefix):return None
        entries[k]=dict(entry,relative=entry['path'][len(prefix):])
    try:
        cmd=[str(home/'.tools/restore/Scripts/python.exe'),'-I',str(home/'Photos/check_rendition.py')]
        if bounce:cmd.append('--bounce')
        p=subprocess.run(cmd,
                         input=json.dumps(entries),capture_output=True,text=True,cwd=root,timeout=60,check=True)
        return json.loads(p.stdout)
    except (OSError,subprocess.SubprocessError,ValueError):return None

def pairing_hashes(parts):
    # A still can appear in an earlier non-Live asset and be stored only once.
    return {entry['sha256'] for part in parts for asset in part['assets']
            for refs in [asset['files']] if 'motion' in refs or 'editedMotion' in refs
            for role,entry in refs.items() if not role.endswith('Xmp')}

def audit(partial=False):
    plan=load(root/'selection.json')
    ensure(plan['settings']==settings,'Settings changed')
    paths={}
    hashes={}
    identifiers={}
    assets=[]
    review=[]
    renditions=[]
    counts=Counter()
    inspected=set()
    parts=[(p,load(p)) for p in sorted(root.glob('part-???.json'))]
    paired=pairing_hashes(m for _,m in parts)
    for manifest,m in parts:
        tag=manifest.stem
        local=root/tag
        if not partial:
            ensure(load(root/(tag+'.checked.json'))['Files']==m['files'],'Invalid receipt')
        with zipfile.ZipFile(local/(tag+'.zip')) as z:
            ensure(json.loads(z.read('index.json'))==m['assets'],'Index mismatch')
            names={'index.json'}
            for asset in m['assets']:
                idx=len(assets)
                original=plan['assets'][idx]
                ensure(original['id']==asset['id'],'Wrong asset order')
                for key in ['filename','created','video']:
                    ensure(asset[key]==original[key],'Metadata mismatch')
                assets.append(asset)
                refs=asset['files']
                needed=set(original['parts'])
                needed.update(k+'Xmp' for k in original['parts'] if k not in ('motion','editedMotion'))
                ensure(set(refs)==needed,'Missing or extra version')
                for role,entry in refs.items():
                    counts[role]+=1
                    if role in original['parts']:
                        ensure(all(entry[k]==v for k,v in original['parts'][role].items()),'Changed source version')
                    path,member,h=entry['path'],entry['member'],entry['sha256']
                    loc=(path,member)
                    ensure(hashes.setdefault(h,loc)==loc,'Duplicate content at two locations')
                    ensure(paths.setdefault(loc,h)==h,'Conflicting location')
                    if h in inspected: continue
                    live=h in paired
                    if path.startswith(settings['pilot']+'/'):
                        rel=path[len(settings['pilot'])+1:]
                        ensure(re.fullmatch(r'batch-\d{3}/[^/\\]+',rel) and not member,'Invalid pilot location')
                        stream=(pilot/rel).open('rb')
                        counts['pilotReferences']+=1
                    else:
                        prefix=settings['destination']+'/'+tag+'/'
                        ensure(path.startswith(prefix) and path[len(prefix):] in m['files'],'Invalid archive reference')
                        if member:
                            ensure(path.endswith('/'+tag+'.zip') and member in z.namelist(),'Missing ZIP member')
                            names.add(member)
                            stream=z.open(member)
                        else: stream=(local/path[len(prefix):]).open('rb')
                    with stream: identifiers[h]=inspect(stream,entry,live)
                    inspected.add(h)
                for role,still in [('motion','original'),('editedMotion','edited')]:
                    if role not in refs: continue
                    if still in refs and identifiers[refs[role]['sha256']] & identifiers[refs[still]['sha256']]:
                        counts[role+'Paired']+=1
                    elif role=='editedMotion' and rendition_candidate(refs,identifiers) and (proof:=verify_rendition(refs)):
                        counts['unpairedMp4Renditions']+=1
                        renditions.append(dict(asset=asset['id'],sha256=refs[role]['sha256'],**proof))
                    elif role=='editedMotion' and bounce_candidate(refs,identifiers) and (proof:=verify_rendition(refs,True)):
                        counts['unpairedBounceRenditions']+=1
                        renditions.append(dict(asset=asset['id'],sha256=refs[role]['sha256'],**proof))
                    else: review.append([idx+1,role,asset['filename']])
            ensure(names==set(z.namelist()) and len(names)==len(z.namelist()),'Uncatalogued or duplicate member')
    ensure(len(assets)==len(set(x['id'] for x in assets)),'Duplicate asset')
    counts.update({'items':len(assets),'videos':sum(x['video'] for x in assets),'uniquePayloads':len(inspected),'review':len(review)})
    print(dict(counts),flush=True)
    if not partial:
        ensure(len(assets)==len(plan['assets']) and 0<len(assets)<=settings['items'],'Incomplete')
        if not settings.get('priority'):ensure(len(assets)==settings['items'],'Incomplete pilot selection')
        out=root/('audit-'+str(time.time_ns())+'.json')
        out.write_text(json.dumps(dict(counts=counts,review=review,assets=assets,renditions=renditions),indent=1),encoding='utf8')
        print(out.name)
    return counts

if __name__=='__main__':
    audit('--partial' in sys.argv)
