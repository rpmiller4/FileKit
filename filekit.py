"""Copy-only Google Drive archive. Python 3.11+ and rclone."""
import argparse, hashlib, json, os, re, subprocess, sys, time
from pathlib import Path

HOME = Path(__file__).resolve().parent

def require(ok, message):
    if not ok:
        raise ValueError(message)

def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf8")
    tmp.replace(path)

def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def scan(root):
    require(root.is_absolute() and root.is_dir(), "Expected an absolute local folder")
    files = {}
    def fail(exc):
        raise exc
    for folder, dirs, names in os.walk(root, onerror=fail):
        for name in dirs + names:
            p = Path(folder) / name
            s = p.lstat()
            require(not (getattr(s,"st_file_attributes",0) & (1024 | 4096)) and not p.is_symlink(), f"Link or offline file: {p}")
            if name in dirs:
                continue
            key = p.relative_to(root).as_posix()
            require(p.is_file() and "\r" not in key and "\n" not in key, f"Unsupported: {key}")
            files[key] = [s.st_size, s.st_mtime_ns]
    require(files, "Empty source")
    return files

def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def baseline(path, files, count):
    hashes = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        h, key = line.split("  ", 1)
        require(re.fullmatch("[0-9a-fA-F]{64}", h) and key in files and key not in hashes, f"Invalid manifest entry: {key}")
        hashes[key] = h.lower()
    require(len(hashes) == count, "Manifest count mismatch")
    return hashes

def cloud(*args):
    return json.loads(subprocess.check_output(["rclone", *args], encoding="utf8"))

def index(rows):
    found = {}
    for row in rows:
        key = row["Path"]
        require(key not in found, f"Duplicate Drive path: {key}")
        found[key] = [row["Size"], row.get("Hashes",{}).get("sha256")]
    return found

def check(keys, files, hashes, remote, allow_missing=False):
    for k in keys:
        if allow_missing and k not in remote:
            continue
        require(remote.get(k) == [files[k][0], hashes[k]], f"Missing or conflicting Drive copy: {k}")

def batches(files):
    group, size = [], 0
    for k in sorted(files, key=lambda k: (files[k][0], k)):
        n = files[k][0]
        if group and ((files[group[0]][0] < 10000 and size+n >= 1_000_000_000) or size+n > 32_000_000_000 or len(group)>=1800):
            yield group
            group, size = [], 0
        group.append(k)
        size += n
    if group:
        yield group

def run(action, cfg, state):
    root, dest = Path(cfg["source"]), cfg["destination"]
    require(re.fullmatch(r"[\w.-]+:[\w .-]+(/[\w .-]+)*",dest) and all(x.strip() not in ("","..",".") for x in dest.split(":")[1].split("/")), "Use a named Drive subfolder")
    require(not state.resolve().is_relative_to(root.resolve()), "Keep state outside source")
    files = scan(root)
    total = sum(x[0] for x in files.values())
    print(f"{len(files):,} files | {total/1e9:.3f} GB | {root} -> {dest}")
    speed = cfg["estimated_upload_mbps"]
    print(f"At {speed} Mbps: {total*8/1e6/speed/3600:.2f} hours plus checks and API overhead")
    hashes = baseline(root/cfg["manifest"],files,cfg["manifest_entries"]) if cfg.get("manifest") else {}
    snap = state/"inventory.json"
    identity = dict(source=str(root), destination=dest, files=files)
    if snap.exists():
        old = read(snap)
        require(old["identity"] == identity, "Source or destination changed. Inspect and use a new archive.")
        for k,h in old["hashes"].items():
            require(hashes.get(k,h)==h, "Manifest changed")
            hashes[k]=h
    if action == "plan":
        return
    require(action=="copy" or snap.exists(), "No saved copy inventory")
    remote = dest.split(":")[0]+":"
    require(any(line.split()[:2]==[remote,"drive"] for line in subprocess.check_output(["rclone","listremotes","--long"],encoding="utf8").splitlines()), "Expected Drive remote")
    def listing():
        return index(cloud("lsjson", dest, "-R","--files-only","--hash","--hash-type","sha256","--fast-list"))
    if action=="copy":
        subprocess.run(["rclone","mkdir",dest],check=True)
    existing = listing()
    require(not (existing.keys()-files.keys()), "Unexpected files at destination")
    if action=="copy":
        free = cloud("about",remote,"--json")["free"]
        require(free >= sum(files[k][0] for k in files.keys()-existing.keys()), "Insufficient Drive space")
    done = 0
    start = time.monotonic()
    for i,group in enumerate(batches(files),1):
        print(f"Batch {i}: hashing {len(group)} files")
        for k in group:
            actual = digest(root/k)
            require(actual == hashes.get(k,actual), f"Local SHA-256 mismatch: {k}")
            hashes[k] = actual
        check(group,files,hashes,existing,action=="copy")
        if action=="copy":
            save(snap,dict(identity=identity,hashes=hashes))
            missing = [k for k in group if k not in existing]
            if missing:
                paths = state/"pending.txt"
                paths.write_text("".join(k+"\n" for k in missing),encoding="utf8")
                subprocess.run(["rclone","copy",str(root),dest,"--files-from-raw",str(paths),
                    "--ignore-existing","--immutable","--transfers",str(cfg["transfers"]),
                    "--drive-chunk-size","32M","--stats","30s","--stats-one-line",
                    "--stats-log-level","NOTICE","--retries","4"],check=True)
                existing = listing()
                check(group,files,hashes,existing)
        done += sum(files[k][0] for k in group)
        print(f"Checked {done/1e9:.3f}/{total/1e9:.3f} GB, estimated hours left {(total-done)*(time.monotonic()-start)/max(done,1)/3600:.2f}")
    require(scan(root)==files, "Source changed during run")
    final = listing()
    require(final.keys()==files.keys(), "Drive file set changed")
    check(files,files,hashes,final)
    save(state/f"verified-{time.time_ns()}.json",dict(identity=identity,sha256=hashes,checked_at=time.time()))
    print("VERIFIED: every file matched by path, size and SHA-256.")

if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=["plan","copy","verify"],nargs="?",default="plan")
    parser.add_argument("--settings",type=Path,default=HOME/"settings.json")
    args = parser.parse_args()
    cfg = read(args.settings)
    state = HOME/"state"/hashlib.sha256(cfg["destination"].encode()).hexdigest()[:16]
    try:
        if args.action!="plan":
            state.mkdir(parents=True,exist_ok=True)
            import msvcrt
            lock = (state/"lock").open("a+b")
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        run(args.action,cfg,state)
    except Exception as exc:
        sys.exit(f"STOPPED: {exc}")




