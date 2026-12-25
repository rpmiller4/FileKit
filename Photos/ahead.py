"""Prepare one subsequent volume while Drive finishes the sealed predecessor."""
from pathlib import Path
import hashlib,json,os,shutil,subprocess,sys,time
home=Path(__file__).resolve().parents[1]
state=home/'state/photos'
def load(path):return json.loads(path.read_text(encoding='utf-8-sig'))
base=load(home/'progressive.settings.json')['destination'].rsplit('/',1)[0]
def folder(n):return state/hashlib.sha256(f'{base}/Photos-{n:03}'.encode()).hexdigest()[:16]
def active():
    try:
        with (state/'queue.lock').open('rb'):return False
    except PermissionError:return True
    except FileNotFoundError:return False

def run():
    import msvcrt
    with (state/'ahead.lock').open('a+b') as lock:
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        while active() and not (state/'pause.txt').exists():
            cfg=load(home/'organize.settings.json')
            if cfg['stageAhead']!=1 or shutil.disk_usage(state).free<max(150,cfg['reserveGiB'])*2**30:return
            n=next(i for i in range(1,1000) if not (folder(i)/'published.json').exists())
            root=folder(n)
            if n>=999:return
            if (root/'staged.json').exists() and not (folder(n+1)/'selection.json').exists():
                if load(root/'staged.json')['items']!=load(home/'progressive.settings.json')['items']:return
                print('Staging ahead',n+1,flush=True)
                env=dict(os.environ,FILEKIT_VOLUME=str(n+1),FILEKIT_STAGE_AHEAD=str(n+1))
                subprocess.run([sys.executable,'-I','-u',str(home/'Photos/stage.py')],env=env,cwd=home,check=True)
                print('Ready',n+1,flush=True)
            time.sleep(10)
if __name__=='__main__':run()
