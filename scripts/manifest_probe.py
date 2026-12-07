#!/usr/bin/env python3
"""Find the smallest manifest the stock updater of a model accepts, by greedy elimination.

Starts from the official manifest's fields (fw + fs parts, blank 16-byte filesystem) and
tries to drop one group of fields at a time. A rejected package leaves the board untouched;
an accepted one converts it, so the board is laid out again (rig_flash_model.py) before the
next try. Rehearsal-rig only. Usage: manifest_probe.py MODEL [--zip package.zip]
"""
import argparse, hashlib, json, os, subprocess, sys, zipfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ap = argparse.ArgumentParser()
ap.add_argument("model")
ap.add_argument("--zip")
a = ap.parse_args()
zpath = a.zip or os.path.expanduser(f"~/rehearsal/official/{a.model}.zip")
z = zipfile.ZipFile(zpath)
official = json.loads(z.read(next(n for n in z.namelist() if n.endswith("manifest.json"))))
APP = official["name"]
IMAGE = open(f"{HERE}/build/slot-bootstrap.bin", "rb").read()
counter = [100]

def sha(d, algo): return getattr(hashlib, algo)(d).hexdigest()

def build(spec, fs_size):
    fs_data = b"\xff" * fs_size
    fw = {"src": f"{APP}.bin", "size": len(IMAGE), "cs_sha1": sha(IMAGE, "sha1")}
    fs = {"src": "fs.bin", "size": len(fs_data), "cs_sha1": sha(fs_data, "sha1")}
    if "sha256" in spec: fw["cs_sha256"] = sha(IMAGE, "sha256"); fs["cs_sha256"] = sha(fs_data, "sha256")
    if "fw_addr" in spec: fw.update({k: official["parts"]["fw"][k] for k in ("addr", "addr1") if k in official["parts"]["fw"]})
    if "fs_addr" in spec: fs.update({k: official["parts"]["fs"][k] for k in ("addr", "addr1") if k in official["parts"]["fs"]})
    if "fs_type" in spec: fs.update(type="fs", fs_size=official["parts"]["fs"]["fs_size"])
    counter[0] += 1
    man = {"name": APP, "version": f"3.{counter[0]}.0", "parts": {"fw": fw, "fs": fs}}
    if "platform" in spec: man["platform"] = "esp8266"
    if "build_id" in spec: man["build_id"] = "probe"
    if "build_timestamp" in spec: man["build_timestamp"] = official["build_timestamp"]
    path = f"{HERE}/build/probe-{a.model}-{counter[0]}.zip"
    prefix = f"{APP}-{man['version']}/"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as o:
        o.writestr(zipfile.ZipInfo(prefix + "manifest.json", (2026, 12, 7, 0, 0, 0)), json.dumps(man, indent=2))
        o.writestr(zipfile.ZipInfo(prefix + fw["src"], (2026, 12, 7, 0, 0, 0)), IMAGE)
        o.writestr(zipfile.ZipInfo(prefix + "fs.bin", (2026, 12, 7, 0, 0, 0)), fs_data)
    return path, man

def accepted(path, tag):
    subprocess.run([f"{HERE}/scripts/ota_test.sh", path, tag, "40"], capture_output=True, text=True)
    return "[stub] result: installed" in open(f"{HERE}/logs/{tag}.log", errors="replace").read()

def relayout():
    subprocess.run([sys.executable, f"{HERE}/scripts/rig_flash_model.py", a.model], capture_output=True, text=True, check=True)

groups = ["build_id", "build_timestamp", "sha256", "fs_type", "fw_addr", "fs_addr", "platform"]
spec = set(groups)
fs_size = 16
relayout()
for g in groups:
    trial = set(spec); trial.discard(g)
    path, man = build(trial, fs_size)
    ok = accepted(path, f"probe-{a.model}-{counter[0]}")
    print(f"drop {g:16s} -> {'accepted' if ok else 'rejected'}", flush=True)
    if ok:
        spec = trial
        relayout()
path, man = build(spec, fs_size)
print("\nminimal accepted manifest for", a.model, ":\n" + json.dumps(man, indent=2))
