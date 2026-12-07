#!/usr/bin/env python3
"""Bench: replay the old unit (2019 firmware, old bootloader, its Wi-Fi filesystem) and let Shelly's own updater take it to 1.14
(which leaves it running from slot 1, with the old bootloader). Usage: bench_to_114.py [--keep]   (--keep: skip the replay)"""
import json, os, subprocess, sys, time, urllib.request
here = os.path.dirname(os.path.abspath(__file__)); ip = "192.168.0.76"
subprocess.run(["docker", "rm", "-f", "stub-capture"], capture_output=True)
if "--keep" not in sys.argv:
    r = subprocess.run([sys.executable, f"{here}/rig_flash_image.py", os.path.expanduser("~/rehearsal/real-shelly-pristine/old-configured-2MiB.bin")], capture_output=True, text=True)
    if r.returncode: sys.exit(r.stdout[-300:] + r.stderr[-300:])
def get(p):
    try: return json.load(urllib.request.urlopen(f"http://{ip}{p}", timeout=3))
    except Exception: return {}
for _ in range(40):
    if get('/ota').get('has_update') is True: break
    time.sleep(2)
urllib.request.urlopen(f"http://{ip}/ota?update=1", timeout=8).read()
t0 = time.time()
while time.time() - t0 < 100:
    fw = get('/shelly').get('fw')
    if fw and fw.startswith('2023'): print(f"bench on {fw} after {time.time() - t0:.0f}s of updating"); time.sleep(12); sys.exit(0)
    time.sleep(2)
sys.exit("own update did not complete")
