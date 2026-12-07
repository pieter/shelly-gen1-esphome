#!/usr/bin/env python3
"""What does the 2019 stock updater need in a package? Greedy elimination on the bench (replay of the real 2019 unit).

Start: the manifest layout of Shelly's own 1.5.6 package (all parts, extra files as shipped) with our slot image as the fw part.
Then drop one group of fields or parts at a time; keep each drop that the updater still accepts. Accepted = the stub ran and
installed (serial); an accepted package converts the bench, so the 2019 image is replayed before the next trial. A rejected
package leaves it unchanged. The shipped Shelly files are used only for these private tests.
Usage: legacy_probe.py [--only group,group]   (bench only; uses rig_port.sh and the MAC guard)
"""
import copy, hashlib, io, json, os, subprocess, sys, time, zipfile
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); HOME = os.path.expanduser("~")
PORT = subprocess.run([f"{HERE}/scripts/rig_port.sh"], capture_output=True, text=True).stdout.strip() or sys.exit("no bench port")
IMG = f"{HOME}/rehearsal/real-shelly-pristine/old-configured-2MiB.bin"
src = zipfile.ZipFile(f"{HOME}/rehearsal/old-fw/SHSW-25_v1.5.6.zip")
mfn = next(n for n in src.namelist() if n.endswith("manifest.json")); pre = mfn[:-13]
official = json.loads(src.read(mfn)); files0 = {p["src"]: src.read(pre + p["src"]) for p in official["parts"].values() if "src" in p}
slot = open(f"{HERE}/build/slot-from-dist.bin", "rb").read()
dockerimg = subprocess.check_output(["docker", "inspect", "esphome", "--format", "{{.Config.Image}}"], text=True).strip()
gid = subprocess.check_output(["getent", "group", "dialout"], text=True).split(":")[2]
n = [200]

def sha(d, a): return getattr(hashlib, a)(d).hexdigest()
def build(drop):
    m = copy.deepcopy(official); files = dict(files0)
    fw = m["parts"]["fw"]; files[fw["src"]] = slot; fw["size"] = len(slot); fw["cs_sha1"] = sha(slot, "sha1"); fw["cs_sha256"] = sha(slot, "sha256")
    n[0] += 1; m["version"] = f"1.5.{n[0]}"
    if "top" in drop: [m.pop(k, None) for k in ("build_id", "build_timestamp")]
    if "sha256" in drop:
        for p in m["parts"].values(): p.pop("cs_sha256", None)
    for part in ("rf_cal_data", "sys_params", "boot_cfg", "boot"):
        if part in drop:
            p = m["parts"].pop(part); files.pop(p.get("src"), None)
    if "fsmeta" in drop:
        for k in ("fs_block_size", "fs_erase_size", "fs_page_size", "fs_size", "type"): m["parts"]["fs"].pop(k, None)
    if "fs16" in drop:
        fs = b"\xff" * 16; p = m["parts"]["fs"]; files[p["src"]] = fs; p["size"] = len(fs); p["cs_sha1"] = sha(fs, "sha1"); p.pop("cs_sha256", None)
    if "fwaddr" in drop: m["parts"]["fw"].pop("addr", None)
    if "fsaddr" in drop: m["parts"]["fs"].pop("addr", None)
    if "platform" in drop: m.pop("platform", None)
    for p in m["parts"].values():                       # sha1 of the shipped files stays valid; refresh for the ones we changed
        if "src" in p and "cs_sha1" in p and p["src"] in files: p["cs_sha1"] = sha(files[p["src"]], "sha1")
    prefix = f"{m['name']}-{m['version']}/"
    order = [p["src"] for p in m["parts"].values() if p.get("src") in files]
    path = f"{HERE}/build/legacy-{n[0]}.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
        z.writestr(zipfile.ZipInfo(prefix + "manifest.json", (2026, 12, 7, 0, 0, 0)), json.dumps(m, indent=2))
        for f in order: z.writestr(zipfile.ZipInfo(prefix + f, (2026, 12, 7, 0, 0, 0)), files[f])
    return path

def replay():
    r = subprocess.run([sys.executable, f"{HERE}/scripts/rig_flash_image.py", IMG], capture_output=True, text=True)
    if r.returncode: sys.exit("replay failed: " + (r.stdout + r.stderr)[-200:])
    for _ in range(45):            # the 2019 firmware only takes a trigger once it has checked for updates and offers one
        try:
            if json.load(__import__("urllib.request").request.urlopen("http://192.168.0.76/ota", timeout=3)).get("has_update") is True: break
        except Exception: pass
        time.sleep(2)
    time.sleep(3)
def trial(label, drop, tries=2):
    for k in range(tries):
        r = trial_once(label, drop)
        if r != "no request": return r == "ok"
        print(f"  ({label}: the unit did not fetch the package, trying again)", flush=True); replay()
    return False
def trial_once(label, drop):
    path = build(drop); log = f"logs/legacy-{label}.log"
    subprocess.run(["docker", "rm", "-f", "stub-capture"], capture_output=True)
    subprocess.run(["docker", "run", "-d", "--rm", "--name", "stub-capture", "--user", "1000:1000", "--group-add", gid, "--device-cgroup-rule=c 188:* rmw", "-v", "/dev:/dev", "-v", f"{HERE}:/work",
                    "--entrypoint", "python3", dockerimg, "/work/tools/serial_capture.py", PORT, "50", f"/work/{log}"], capture_output=True)
    time.sleep(2)
    out = subprocess.run([sys.executable, f"{HERE}/scripts/real_ota_probe.py", "192.168.0.76", path, "--seconds", "42"], capture_output=True, text=True).stdout
    subprocess.run(["docker", "wait", "stub-capture"], capture_output=True)
    text = open(f"{HERE}/{log}", errors="replace").read()
    ok = "[stub] result: installed" in text
    dl = "sent all" if "sent all" in out else ("closed early" if "client closed" in out else "no request")
    if dl == "no request": return "no request"
    print(f"{label:28s} {'ACCEPTED' if ok else 'rejected':9s} (download: {dl})", flush=True)
    return "ok" if ok else "rejected"

groups = ["top", "sha256", "rf_cal_data", "sys_params", "boot_cfg", "boot", "fsmeta", "fs16", "fwaddr", "fsaddr", "platform"]
only = None
if "--only" in sys.argv: only = sys.argv[sys.argv.index("--only") + 1].split(",")
drop = set(); skip = set()
if "--drop-init" in sys.argv: drop = set(sys.argv[sys.argv.index("--drop-init") + 1].split(","))
if "--skip" in sys.argv: skip = set(sys.argv[sys.argv.index("--skip") + 1].split(","))
replay()
if "--no-baseline" not in sys.argv:
    print("baseline (1.5.6 layout, fw replaced) first:", flush=True)
    if not trial("baseline", set()): sys.exit("baseline rejected: harness problem")
    replay()
for g in groups:
    if (only and g not in only) or g in skip or g in drop: continue
    if trial(f"drop {g}", drop | {g}):
        drop.add(g); replay()
print("\nmanifest the 2019 updater accepts, after dropping:", sorted(drop))
print(json.dumps(json.loads(zipfile.ZipFile(build(drop)).read(zipfile.ZipFile(build(drop)).namelist()[0])), indent=1))
