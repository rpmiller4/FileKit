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

def difference(x,y):
    return sum(abs(i-j) for i,j in zip(x,y))/len(x)

def bounce_frames(sample,original,edited,detail=None,cropped=None):
    n=len(edited)
    if n<12 or n%2 or statistics.stdev(sample)<20 or difference(sample,edited[0])>3:
        raise ValueError('Unconfirmed key frame')
    activity=detail or edited
    if max(difference(activity[0],f) for f in activity)<1:
        raise ValueError('Static clip')
    if max(difference(edited[i],edited[-i]) for i in range(1,n//2))>1:
        raise ValueError('Not a mirrored sequence')
    if any(min(difference(f,g) for g in original)>10 for f in edited):
        if not cropped or any(min(difference(f,g) for g in cropped)>5 for f in edited):
            raise ValueError('Unrelated frames')

def verify_bounce(data):
    if any(b[4:12]!=b'ftypqt  ' for b in data[1:]):raise ValueError('Expected QuickTime')
    with Image.open(io.BytesIO(data[0])) as im:
        sample=ImageOps.exif_transpose(im).convert('L').resize((64,48)).tobytes()
    clips=[]
    dates=[]
    detail=[]
    cropped=[]
    for i,b in enumerate(data[1:]):
        with av.open(io.BytesIO(b)) as stream:
            dates.append(stream.metadata.get('com.apple.quicktime.creationdate'))
            if i and stream.metadata.get('com.apple.photos.variation-identifier')!='0':
                raise ValueError('Unknown variation')
            duration=stream.duration
            if not duration or not 0<duration<=10000000:raise ValueError('Unexpected duration')
            frames=[]
            for frame in stream.decode(video=0):
                if frame.is_corrupt or len(frames)>=180:raise ValueError('Unexpected frame')
                im=frame.to_image().convert('L').rotate(frame.rotation,expand=True)
                frames.append(im.resize((64,48)).tobytes())
                if i:
                    detail.append(im.resize((128,96)).tobytes())
                elif abs(frame.rotation)==90:
                    # A portrait variation may trim a fixed 5% border on each edge.
                    w,h=im.size
                    cropped.append(im.resize((64,48),box=(w*.05,h*.05,w*.95,h*.95)).tobytes())
            if len(frames)<2:raise ValueError('Incomplete clip')
            clips.append(frames)
    if not dates[0] or dates[0]!=dates[1]:raise ValueError('Capture dates disagree')
    bounce_frames(sample,*clips,detail=detail,cropped=cropped)
    return dict(kind='unpairedBounce',frames=len(frames),durationUs=duration,
                meanPixelDifference=round(difference(sample,frames[0]),3))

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
    if sys.argv[1:]==['--bounce']:
        print(json.dumps(verify_bounce(data)))
        sys.exit(0)
    if data[2][4:8]!=b'ftyp' or data[2][8:12] not in (b'mp41',b'mp42',b'isom'):raise ValueError('Unrecognized MP4')
    print(json.dumps(verify([io.BytesIO(b) for b in data])))
