"""Check the isolated rclone profile against immutable publication receipts."""
from pathlib import Path
import configparser,hashlib,json,re,subprocess,sys,datetime

state=Path(__file__).resolve().parents[1]/'state/photos'
profile=state/'oauth-filekit/rclone.conf'
marker=state/'drive-profile.local.json'

def require(ok,message):
    if not ok:raise ValueError(message)

def identity():
    config=configparser.RawConfigParser()
    config.read(profile,encoding='utf-8-sig')
    require(config.sections()==['gdrive'],'Expected just the dedicated gdrive remote')
    remote=config['gdrive']
    require(remote.get('type')=='drive' and remote.get('client_id') and remote.get('client_secret'),'Missing dedicated Drive credentials')
    require(json.loads(remote.get('token','{}')).get('refresh_token'),'Complete Google authorization first')
    return hashlib.sha256(remote['client_id'].encode()).hexdigest()

def check():
    client=identity()
    def cloud(*args):
        p=subprocess.run(['rclone','--config',str(profile),*args,'--timeout','90s','--retries','2'],capture_output=True)
        require(not p.returncode and b"shared Google Drive client_id" not in p.stderr,'Drive check failed or shared client detected')
        return p.stdout
    n=0
    for receipt in sorted(state.glob('*/published.json')):
        row=json.loads(receipt.read_text(encoding='utf-8-sig'))
        path,h=row['path'],row['sha256']
        require(re.fullmatch('gdrive:FileKit-Photos/Manifests/[A-Za-z0-9_-]+/FileKit-[a-f0-9]{64}[.]sqlite',path) and path.endswith('/FileKit-'+h+'.sqlite'),'Invalid receipt')
        obj=json.loads(cloud('lsjson',path,'--stat','--hash','--hash-type','sha256'))
        local=state/path.split('/')[-1]
        require(obj['Hashes']['sha256']==h==hashlib.sha256(local.read_bytes()).hexdigest() and obj['Size']==local.stat().st_size,'Snapshot mismatch')
        n+=1
    require(n,'No published local checkpoint')
    print('Matched published manifest hashes:',n,flush=True)
    root=state/hashlib.sha256(b'gdrive:FileKit-Photos/Photos-001').hexdigest()[:16]
    package=json.loads((root/'part-001.checked.json').read_text(encoding='utf-8-sig'))['Files']['part-001.zip']
    data=cloud('cat','gdrive:FileKit-Photos/Photos-001/part-001/part-001.zip')
    require(len(data)==package['Size'] and hashlib.sha256(data).hexdigest()==package['Sha256'],'Archive readback mismatch')
    print('Archive readback passed. No remote changes made.')
    require(client==identity(),'Profile changed during verification')
    return client

def main():
    if sys.argv[1:]==['--local']:
        require(json.loads(marker.read_text())['clientHash']==identity(),'Dedicated client changed. Verify before using it.')
        return
    if sys.argv[1:]==['--activate']:
        # FileKit holds this lock exclusively for the lifetime of the Windows queue.
        require(sys.platform=='win32','Only supported on the Windows queue')
        with (state/'queue.lock').open('a+b'):
            client=check()
            with marker.open('x',encoding='ascii') as out:
                json.dump(dict(clientHash=client,verifiedUtc=datetime.datetime.now(datetime.timezone.utc).isoformat()),out)
        print('Dedicated profile selected for FileKit archive commands.')
        return
    require(len(sys.argv)==1,'Use --activate, --local or no arguments')
    check()

if __name__=='__main__':
    try:main()
    except Exception as exc:
        sys.exit(str(exc) if type(exc)==ValueError else 'Profile verification stopped. Check local configuration and receipts.')
