from filekit import HOME, cloud, read, index, check, require, hashlib
import argparse
from pathlib import Path

def status(cfg):
    dest = cfg["destination"]
    state = HOME/"state"/hashlib.sha256(dest.encode()).hexdigest()[:16]
    snap = read(state/"inventory.json")
    files = snap["identity"]["files"]
    require(snap["identity"]["source"]==str(Path(cfg["source"])), "Unexpected source")
    rows = index(cloud("lsjson",dest,"-R","--files-only","--hash","--hash-type","sha256","--fast-list"))
    require(rows.keys() <= files.keys(), "Unexpected files on Drive")
    known = rows.keys() & snap["hashes"].keys()
    check(known,files,snap["hashes"],rows)
    done = sum(files[k][0] for k in known)
    total = sum(v[0] for v in files.values())
    print(f"Drive matches saved SHA-256: {len(known):,}/{len(files):,} files | {done/1e9:.3f}/{total/1e9:.3f} GB")
    print(f"Remaining at {cfg['estimated_upload_mbps']} Mbps: {(total-done)*8/1e6/cfg['estimated_upload_mbps']/3600:.2f} h plus overhead")
    print("Snapshot comparison only. Run filekit.py verify after copying to recheck local files.")

if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--settings",type=Path,default=HOME/"settings.json")
    try:
        status(read(parser.parse_args().settings))
    except Exception as error:
        raise SystemExit(f"Status unavailable: {error}")
