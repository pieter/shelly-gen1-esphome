#!/usr/bin/env python3
"""Find the smallest manifest the stock updater accepts, by greedy elimination.

Starts from a hand-written manifest (fw + fs parts, blank filesystem) and tries to
drop one group of fields at a time. A rejected package leaves the board untouched; an
accepted one converts it, so the board is put back to golden (scripts/rig_restore.sh)
before the next try. Rehearsal-rig only. Needs build/stub.bin and the official zip
(only to copy the field values of the starting point).
"""
import copy, hashlib, json, os, subprocess, sys, zipfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OFFICIAL = os.path.expanduser("~/rehearsal/shelly25-stock/SHSW-25.zip")
IMAGE = open(f"{HERE}/build/real-slot6.bin", "rb").read()      # stub + ESPHome bootstrap
z = zipfile.ZipFile(OFFICIAL)
official = json.loads(z.read("switch25-1.0/manifest.json"))
counter = [100]


def sha(d, algo): return getattr(hashlib, algo)(d).hexdigest()


def build(spec, fs_size):
    """spec: the optional fields that are present. Returns (zip path, manifest)."""
    fs_data = b"\xff" * fs_size
    fw = {"src": "switch25.bin", "size": len(IMAGE)}
    fs = {"src": "fs.bin", "size": len(fs_data)}
    if "fw_sha1" in spec: fw["cs_sha1"] = sha(IMAGE, "sha1")
    if "fs_sha1" in spec: fs["cs_sha1"] = sha(fs_data, "sha1")
    counter[0] += 1
    man = {"name": "switch25", "version": f"3.{counter[0]}.0", "parts": {"fw": fw, "fs": fs}}
    if "platform" in spec: man["platform"] = "esp8266"
    if "build_id" in spec: man["build_id"] = "probe"
    if "build_timestamp" in spec: man["build_timestamp"] = official["build_timestamp"]
    path = f"{HERE}/build/probe-{counter[0]}.zip"
    prefix = f"switch25-{man['version']}/"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as o:
        o.writestr(zipfile.ZipInfo(prefix + "manifest.json", (2026, 12, 7, 0, 0, 0)), json.dumps(man, indent=2))
        o.writestr(zipfile.ZipInfo(prefix + "switch25.bin", (2026, 12, 7, 0, 0, 0)), IMAGE)
        o.writestr(zipfile.ZipInfo(prefix + "fs.bin", (2026, 12, 7, 0, 0, 0)), fs_data)
    return path, man


def accepted(path, tag):
    subprocess.run([f"{HERE}/scripts/ota_test.sh", path, tag, "40"], capture_output=True, text=True)
    return "[stub] result: installed" in open(f"{HERE}/logs/{tag}.log", errors="replace").read()


def restore():
    subprocess.run([f"{HERE}/scripts/rig_restore.sh"], capture_output=True, text=True, check=True)


groups = ["platform", "build_id", "build_timestamp", "fw_sha1", "fs_sha1"]
spec = set(groups)
fs_size = 4096
results = []
trials = [(g, None) for g in groups] + [("fs_size", n) for n in (256, 16, 0)]
for g, n in trials:
    trial, trial_fs = set(spec), fs_size
    if n is not None: trial_fs = n
    else: trial.discard(g)
    path, man = build(trial, trial_fs)
    ok = accepted(path, f"probe{counter[0]}")
    label = g if n is None else f"{g}={n}"
    print(f"drop/try {label:18s} -> {'accepted' if ok else 'rejected'}", flush=True)
    if ok:
        spec, fs_size = trial, trial_fs
        restore()
final, man = build(spec, fs_size)
print("\nminimal accepted manifest:\n" + json.dumps(man, indent=2))
