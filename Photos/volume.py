import os, json
from pathlib import Path
home=Path(__file__).resolve().parents[1]
volume=os.getenv("FILEKIT_VOLUME")
cfg=json.loads((home/("progressive.settings.json" if volume else "archive.settings.json")).read_text(encoding="utf-8-sig"))
if volume:
    if not volume.isdecimal() or not 1<=int(volume)<=999: raise ValueError("Invalid volume")
    cfg["destination"]=cfg["destination"].rsplit("/",1)[0]+f"/Photos-{int(volume):03}"
