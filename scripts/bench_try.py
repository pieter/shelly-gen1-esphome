#!/usr/bin/env python3
"""Serve one package to the bench board's stock updater and report whether the stub ran and installed.
Usage: bench_try.py package.zip [--replay]   (--replay: first put the old 2019 unit image back and wait for it to offer an update)
Bench only: uses rig_port.sh and the MAC guard (through rig_flash_image.py)."""
import json, os, subprocess, sys, time, urllib.request
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); HOME = os.path.expanduser("~")
PORT = subprocess.run([f"{HERE}/scripts/rig_port.sh"], capture_output=True, text=True).stdout.strip() or sys.exit("no bench port")
img = subprocess.check_output(["docker", "inspect", "esphome", "--format", "{{.Config.Image}}"], text=True).strip()
gid = subprocess.check_output(["getent", "group", "dialout"], text=True).split(":")[2]
pkg = sys.argv[1]
def offered():
    try: return json.load(urllib.request.urlopen("http://192.168.0.76/ota", timeout=3)).get("has_update") is True
    except Exception: return False
def replay():
    r = subprocess.run([sys.executable, f"{HERE}/scripts/rig_flash_image.py", f"{HOME}/rehearsal/real-shelly-pristine/old-configured-2MiB.bin"], capture_output=True, text=True)
    if r.returncode: sys.exit("replay failed: " + (r.stdout + r.stderr)[-200:])
    for _ in range(45):
        if offered(): break
        time.sleep(2)
    time.sleep(3)
if "--replay" in sys.argv: replay()
for attempt in range(2):
    subprocess.run(["docker", "rm", "-f", "stub-capture"], capture_output=True)
    subprocess.run(["docker", "run", "-d", "--rm", "--name", "stub-capture", "--user", "1000:1000", "--group-add", gid, "--device-cgroup-rule=c 188:* rmw", "-v", "/dev:/dev", "-v", f"{HERE}:/work",
                    "--entrypoint", "python3", img, "/work/tools/serial_capture.py", PORT, "50", "/work/logs/bench-try.log"], capture_output=True)
    time.sleep(2)
    out = subprocess.run([sys.executable, f"{HERE}/scripts/real_ota_probe.py", "192.168.0.76", pkg, "--seconds", "42"], capture_output=True, text=True).stdout
    subprocess.run(["docker", "wait", "stub-capture"], capture_output=True)
    if "GET " in out: break
    print("(the unit did not fetch the package; replaying and trying again)", flush=True); replay()
text = open(f"{HERE}/logs/bench-try.log", errors="replace").read()
dl = "sent all" if "sent all" in out else ("closed early" if "client closed" in out else "no request")
verdict = "stub INSTALLED" if "[stub] result: installed" in text else ("stub ran, error" if "[stub]" in text else "stub did not run")
print(f"{os.path.basename(pkg)}: download {dl}; {verdict}")
