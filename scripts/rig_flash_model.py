#!/usr/bin/env python3
"""Lay out the rehearsal board like a factory-fresh Shelly of a given model and version.

Builds the full flash image from the model's official package (bootloader with patched
flash parameters, firmware, system parameters) at the manifest addresses. The filesystem
is the golden rig's, so the stock firmware joins the home Wi-Fi without a phone step
(it holds the Wi-Fi settings; the model's own filesystem is not used).
Usage: rig_flash_model.py MODEL [--zip path/to/MODEL-or-old-version.zip]
Rehearsal-rig only; the golden image contains the Wi-Fi password.
"""
import argparse, json, os, subprocess, sys, tempfile, time, urllib.request, zipfile

HOME = os.path.expanduser("~")
TTY = __import__("subprocess").run([__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "rig_port.sh")], capture_output=True, text=True).stdout.strip() or __import__("sys").exit("no bench serial port (see rig_port.sh)")
SHELLY = os.environ.get("SHELLY_IP", "192.168.0.76")
GOLDEN = f"{HOME}/rehearsal/golden/rig-stock-clean-2MiB.bin"

ap = argparse.ArgumentParser()
ap.add_argument("model")
ap.add_argument("--zip")
ap.add_argument("--own-fs", action="store_true", help="use the package's own filesystem (no Wi-Fi settings: stock starts its setup access point)")
a = ap.parse_args()

z = zipfile.ZipFile(a.zip or f"{HOME}/rehearsal/official/{a.model}.zip")
mf = next(n for n in z.namelist() if n.endswith("manifest.json"))
prefix = mf[: -len("manifest.json")]
m = json.loads(z.read(mf))
parts = m["parts"]
size = 4 * 1024 * 1024 if max(p.get("addr", 0) for p in parts.values()) >= 0x200000 else 2 * 1024 * 1024
img = bytearray(b"\xff" * size)

def put(addr, data):
    img[addr : addr + len(data)] = data

boot = bytearray(z.read(prefix + parts["boot"]["src"]))
boot[2], boot[3] = 0x02, 0x30 if size == 2 * 1024 * 1024 else 0x40   # DIO, 40 MHz, 2 MB / 4 MB
put(parts["boot"]["addr"], bytes(boot))
put(parts["fw"]["addr"], z.read(prefix + parts["fw"]["src"]))
golden = open(GOLDEN, "rb").read()
put(parts["fs"]["addr"], z.read(prefix + parts["fs"]["src"]) if a.own_fs else golden[0xBB000 : 0xBB000 + parts["fs"]["fs_size"]])   # golden fs: Wi-Fi settings live here
if "sys_params" in parts:
    put(parts["sys_params"]["addr"], z.read(prefix + parts["sys_params"]["src"]))

if subprocess.run([os.path.join(os.path.dirname(os.path.abspath(__file__)), "rig_guard.sh")]).returncode: sys.exit(1)
with tempfile.TemporaryDirectory() as tmp:
    os.chmod(tmp, 0o755)
    path = os.path.join(tmp, "image.bin")
    open(path, "wb").write(img)
    os.chmod(path, 0o644)
    image = subprocess.check_output(["docker", "inspect", "esphome", "--format", "{{.Config.Image}}"], text=True).strip()
    gid = subprocess.check_output(["getent", "group", "dialout"], text=True).split(":")[2]
    def run(*args):
        r = subprocess.run(["docker", "run", "--rm", "--user", "1000:1000", "--group-add", gid, "--device", TTY, "-v", f"{tmp}:/img:ro",
                            "--entrypoint", "python3", image, "-m", "esptool", "--port", TTY, "--baud", "460800", *args], capture_output=True, text=True)
        if r.returncode:
            sys.exit(f"esptool failed: {r.stdout[-300:]} {r.stderr[-300:]}")
    run("erase-flash")
    run("write-flash", "--flash-mode", "dio", "--flash-freq", "40m", "--flash-size", "4MB" if size > 2 * 1024 * 1024 else "2MB", "0x0", "/img/image.bin")

if a.own_fs:
    print("flashed with the package's own filesystem; not waiting for the network")
    sys.exit(0)
print(f"flashed {a.model} ({m['name']} {m['build_id']}), waiting for it on the network...", flush=True)
for i in range(60):
    try:
        d = json.load(urllib.request.urlopen(f"http://{SHELLY}/shelly", timeout=2))
        print(f"up after {i * 2 + 4} s: type {d['type']}, fw {d['fw']}")
        sys.exit(0)
    except Exception:
        time.sleep(2)
sys.exit("board did not answer within 2 minutes")
