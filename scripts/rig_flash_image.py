#!/usr/bin/env python3
"""Write a complete 2 MiB flash image to the rehearsal board and wait for the stock firmware on the network.
Usage: rig_flash_image.py image.bin     (guarded: only the bench board, matched by MAC; see rig_guard.sh)
"""
import json, os, subprocess, sys, tempfile, time, urllib.request
TTY = __import__("subprocess").run([__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "rig_port.sh")], capture_output=True, text=True).stdout.strip() or __import__("sys").exit("no bench serial port (see rig_port.sh)"); SHELLY = os.environ.get("SHELLY_IP", "192.168.0.76")
here = os.path.dirname(os.path.abspath(__file__))
if subprocess.run([os.path.join(here, "rig_guard.sh")]).returncode: sys.exit(1)
img = open(sys.argv[1], "rb").read()
assert len(img) == 0x200000, "expected a 2 MiB image"
image = subprocess.check_output(["docker", "inspect", "esphome", "--format", "{{.Config.Image}}"], text=True).strip()
gid = subprocess.check_output(["getent", "group", "dialout"], text=True).split(":")[2]
with tempfile.TemporaryDirectory() as tmp:
    os.chmod(tmp, 0o755); open(f"{tmp}/i.bin", "wb").write(img); os.chmod(f"{tmp}/i.bin", 0o644)
    def esptool(*a):
        r = subprocess.run(["docker", "run", "--rm", "--user", "1000:1000", "--group-add", gid, "--device", TTY, "-v", f"{tmp}:/img:ro", "--entrypoint", "python3", image,
                            "-m", "esptool", "--port", TTY, "--baud", "460800", *a], capture_output=True, text=True)
        if r.returncode: sys.exit(f"esptool failed: {r.stdout[-200:]} {r.stderr[-200:]}")
    esptool("erase-flash"); esptool("write-flash", "--flash-mode", "dio", "--flash-freq", "40m", "--flash-size", "2MB", "0x0", "/img/i.bin")
print("written; waiting for it on the network...", flush=True)
for i in range(60):
    try:
        d = json.load(urllib.request.urlopen(f"http://{SHELLY}/shelly", timeout=2)); print(f"up after {i * 2 + 4} s: type {d['type']}, fw {d['fw']}"); sys.exit(0)
    except Exception: time.sleep(2)
sys.exit("did not answer within 2 minutes")
