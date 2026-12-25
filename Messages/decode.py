"""Verify actual media by decoding each unique object once at idle priority."""
import runpy,time,os,sys,sqlite3,hashlib,warnings
from pathlib import Path
from contextlib import closing
v=runpy.run_path(str(Path(__file__).with_name('consolidate.py')))
out=v['out']

def decode(path,ext):
    if ext=='bin':return 'unknown-format',0
    if ext in ('mp4','mov','3gp'):
        import av
        av.logging.set_level(av.logging.PANIC)
        with path.open('rb') as f,av.open(f,format='mov',options={'enable_drefs':'0','use_absolute_path':'0'}) as container:
            if not container.streams.video:return 'no-video',0
            for stream in container.streams.video:
                stream.codec_context.thread_count=1
                stream.codec_context.options={'err_detect':'explode'}
            frames=0
            for frame in container.decode(video=0):
                if frame.is_corrupt:return 'damaged-frame',frames
                frames+=1
            expected=container.streams.video[0].frames
            if not frames or (expected and frames<expected):return 'check-frame-count',frames
            return 'ok',frames
    import pillow_heif
    from PIL import Image
    pillow_heif.register_heif_opener(decode_threads=1)
    with warnings.catch_warnings():
        warnings.simplefilter('error',Image.DecompressionBombWarning)
        with Image.open(path,formats=['JPEG','PNG','GIF','WEBP','HEIF','AVIF','TIFF']) as image:
            frames=getattr(image,'n_frames',1)
            if frames<1:return 'empty',0
            for n in range(frames):
                image.seek(n)
                image.load()
    return 'ok',frames

def process(c,follow,quiet=False):
    start=time.monotonic()
    count=0
    while True:
        rows=c.execute('select hash,ext,bytes from objects where decode is null order by bytes limit 40').fetchall()
        if not rows:
            if not follow:break
            if follow.exists():
                follow=None
                continue
            v['check'](time.monotonic()-start<86400,'Copy wait expired')
            time.sleep(10)
            continue
        updates=[]
        for h,ext,size in rows:
            v['pause']()
            file=out/'objects'/h[:2]/(h+'.'+ext)
            v['check'](file.resolve().is_relative_to(out.resolve()) and v['safe'](file).st_size==size and v['digest'](file)==h,'Object integrity failure')
            try:status,frames=decode(file,ext)
            except Exception as e:status='review-'+type(e).__name__; frames=0
            updates.append((status,frames,h))
            if ext in ('mov','mp4','3gp'):
                with c:c.executemany('update objects set decode=?,frames=? where hash=?',updates)
                updates.clear()
            count+=1
            if count%100==0:v['summary'](c)
            time.sleep(0.025)
        with c:c.executemany('update objects set decode=?,frames=? where hash=?',updates)
    if not quiet:
        v['summary'](c)
        print('Decode pass finished',flush=True)

if __name__=='__main__':
    import msvcrt
    v['low']()
    with (out/'decode.lock').open('a+b') as lock,closing(v['db']()) as c:
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        process(c,Path(sys.argv[1]) if len(sys.argv)>1 else None)
