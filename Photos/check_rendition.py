"""Check a restored MP4 rendition against a paired original and edited JPEG."""
import av, io, zipfile, hashlib, json, statistics, sys
from pathlib import Path
from PIL import Image, ImageOps

def verify(files):
    still, original, edited=files
    with Image.open(still) as im:
        sample=ImageOps.exif_transpose(im).convert('L').resize((64,48)).tobytes()
    if statistics.stdev(sample)<20:raise ValueError('Low detail')
    results=[]
    for path in [original,edited]:
        with av.open(path) as stream:
            scores=[]
            for frame in stream.decode(video=0):
                if frame.is_corrupt:raise ValueError('Corrupt frame')
                pixels=frame.to_image().convert('L').resize((64,48)).tobytes()
                scores.append(sum(abs(x-y) for x,y in zip(sample,pixels))/len(sample))
            results.append((len(scores),stream.duration,min(scores)))
    if not results[0][1] or results[0][1]<1 or results[0][:2]!=results[1][:2] or results[1][0]<2 or results[1][2]>5:
        raise ValueError('Review needed')
    return dict(frames=results[1][0],durationUs=results[1][1],meanPixelDifference=round(results[1][2],3))

def media(root,ref):
    path=(root/ref['relative']).resolve()
    if not path.is_relative_to(root) or not 0<ref['size']<=64*1024**2:raise ValueError('Invalid reference')
    if ref['member']:
        with zipfile.ZipFile(path) as z:
            if z.getinfo(ref['member']).file_size!=ref['size']:raise ValueError('Size mismatch')
            data=z.read(ref['member'])
    else:
        if path.stat().st_size!=ref['size']:raise ValueError('Size mismatch')
        data=path.read_bytes()
    if hashlib.sha256(data).hexdigest()!=ref['sha256']:raise ValueError('Mismatched bytes')
    return data

if __name__=='__main__':
    refs=json.load(sys.stdin)
    root=Path.cwd().resolve()
    data=[media(root,refs[k]) for k in ('edited','motion','editedMotion')]
    if data[2][4:8]!=b'ftyp' or data[2][8:12] not in (b'mp41',b'mp42',b'isom'):raise ValueError('Unrecognized MP4')
    print(json.dumps(verify([io.BytesIO(b) for b in data])))
