#!/usr/bin/env python3
"""Landing slot x manifest variant, on the bench board running stock 1.14 with the old bootloader.
For each trial: read the boot config, serve the variant package while recording the serial port, read the config again.
Official-package repacks flip the running slot (one install = the other slot), used to reach both states. Bench only.
"""
import json, os, struct, subprocess, sys, time, urllib.request
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); IP = "192.168.0.76"; TTY = __import__("subprocess").run([__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "rig_port.sh")], capture_output=True, text=True).stdout.strip() or __import__("sys").exit("no bench serial port (see rig_port.sh)")
img = subprocess.check_output(["docker", "inspect", "esphome", "--format", "{{.Config.Image}}"], text=True).strip()
gid = subprocess.check_output(["getent", "group", "dialout"], text=True).split(":")[2]
if subprocess.run([f"{HERE}/scripts/rig_guard.sh"], stderr=subprocess.DEVNULL).returncode: sys.exit("not the bench board")

def esptool_read(addr, n):
    out = f"/d/m-{addr:x}.bin"
    subprocess.run(["docker", "run", "--rm", "--user", "1000:1000", "--group-add", gid, "--device", TTY, "-v", f"{HERE}/build/dumps:/d", "--entrypoint", "sh", img, "-c",
                    f"python3 -m esptool --chip esp8266 --port {TTY} --baud 460800 read-flash {addr:#x} {n:#x} {out} >/dev/null 2>&1"], capture_output=True)
    return open(f"{HERE}/build/dumps/m-{addr:x}.bin", "rb").read()
def config():
    c = struct.unpack('<BBBBBBBBBBxx4I4I', esptool_read(0x1000, 0x1000)[:44])
    return {"current": c[3], "previous": c[6], "first_boot": c[7], "size0": hex(c[14]), "size1": hex(c[15])}
def stock_fw():
    try: return json.load(urllib.request.urlopen(f"http://{IP}/shelly", timeout=3))["fw"]
    except Exception: return None
def wait_stock(sec=90):
    t = time.time()
    while time.time() - t < sec:
        if stock_fw(): return True
        time.sleep(2)
    return False
def trial(label, pkg, secs=45):
    subprocess.run(["docker", "rm", "-f", "stub-capture"], capture_output=True)
    cfg0 = config(); log = f"logs/matrix-{label}.log"
    subprocess.run(["docker", "run", "-d", "--rm", "--name", "stub-capture", "--user", "1000:1000", "--group-add", gid, "--device-cgroup-rule=c 188:* rmw", "-v", "/dev:/dev",
                    "-v", f"{HERE}:/work", "--entrypoint", "python3", img, "/work/tools/serial_capture.py", TTY, str(secs), f"/work/{log}"], capture_output=True)
    time.sleep(2)
    r = subprocess.run([sys.executable, f"{HERE}/scripts/real_ota_probe.py", IP, pkg, "--seconds", str(secs - 5)], capture_output=True, text=True).stdout
    subprocess.run(["docker", "wait", "stub-capture"], capture_output=True)
    text = open(f"{HERE}/{log}", errors="replace").read()
    dl = "sent all" if "sent all" in r else ("closed early" if "client closed" in r else "no request")
    stub = "stub installed" if "[stub] result: installed" in text else ("stub ran, error" if "[stub]" in text else "stub did not run")
    wait_stock(60); cfg1 = config()
    print(f"{label:34s} download: {dl:12s} | {stub:16s} | current {cfg0['current']} -> {cfg1['current']}, sizes {cfg1['size0']}/{cfg1['size1']}", flush=True)
    return stub == "stub installed"
def toggle(version="1.0.1"):
    print("  (official repack to flip the running slot)", flush=True)
    subprocess.run([sys.executable, f"{HERE}/scripts/real_ota_probe.py", IP, f"{HERE}/build/stock-repack.zip", "--seconds", "50"], capture_output=True)
    wait_stock(60)

variants = [("M0-minimal", "dist/SHSW-25.zip"), ("V1-addr", "build/s2-V1-addr.zip"), ("V2-addr-addr1", "build/s2-V2-addr-addr1.zip"), ("V3-all-addr", "build/s2-V3-all-addr.zip")]
only = os.environ.get("VARIANTS"); states = [int(x) for x in os.environ.get("STATES", "1,0").split(",")]
variants = [v for v in variants if not only or v[0] in only.split(",")]
for state in states:
    cur = config()["current"]
    if cur != state: toggle(); cur = config()["current"]
    print(f"--- bench runs from slot {cur}; the package lands in slot {1 - cur}", flush=True)
    for name, pkg in variants:
        if trial(f"run{cur}-{name}", pkg): print("converted; stopping (restore the bench before continuing)"); sys.exit(0)
