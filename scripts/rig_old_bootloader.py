#!/usr/bin/env python3
"""Put the rehearsal board in the state of an old unit (plain rBoot v1.2.1, boot config in the plain layout)
with OUR slot image installed in slot 1 and an old stock firmware in slot 0, the way the stock updater would
have left it, and watch what the old bootloader and the stub do. Rehearsal-rig only.
Usage: rig_old_bootloader.py [--current N] [--slot-image build/slot-bootstrap.bin] [--seconds 100]
Plain rBoot config (raburton/rboot v1.2.1): magic 0xE1, version, mode, current_rom, gpio_rom, count, 2 unused, roms[4] (u32 LE).
"""
import argparse, os, struct, subprocess, sys, tempfile, zipfile

HOME = os.path.expanduser("~"); HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TTY = __import__("subprocess").run([__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "rig_port.sh")], capture_output=True, text=True).stdout.strip() or __import__("sys").exit("no bench serial port (see rig_port.sh)")
ap = argparse.ArgumentParser()
ap.add_argument("--current", type=int, default=1)
ap.add_argument("--slot-image", default=f"{HERE}/build/slot-bootstrap.bin")
ap.add_argument("--old-zip", default=f"{HOME}/rehearsal/old-fw/SHSW-25_v1.7.0.zip")
ap.add_argument("--seconds", type=int, default=100)
ap.add_argument("--layout", choices=["cesanta", "plain"], default="cesanta", help="config struct layout: slot addresses at byte 12 (Cesanta fork, and what the old Shelly bootloader seems to read) or at byte 8 (raburton/rboot)")
ap.add_argument("--fill-extra", action="store_true", help="also fill roms_sizes and fs_addresses/sizes (an old stock firmware may leave them empty)")
ap.add_argument("--name", default="old-bootloader")
a = ap.parse_args()

z = zipfile.ZipFile(a.old_zip); pre = next(n for n in z.namelist() if n.endswith("manifest.json"))[:-13]
import json; parts = json.loads(z.read(pre + "manifest.json"))["parts"]
img = bytearray(b"\xff" * 0x200000)
boot = bytearray(z.read(pre + parts["boot"]["src"])); boot[2], boot[3] = 0x02, 0x30
img[0:len(boot)] = boot
if a.layout == "plain":
    cfg = struct.pack("<BBBBBBBB4I", 0xE1, 1, 0, a.current, 0, 2, 0, 0, 0x8000, 0x108000, 0, 0)
else:
    extra = ([0xB2FF0, 0xB2FF0, 0, 0], [0xBB000, 0x1BB000, 0, 0], [0x40000, 0x40000, 0, 0]) if a.fill_extra else ([0] * 4, [0] * 4, [0] * 4)
    cfg = struct.pack("<BBBBBBBBBBxx4I4I4I4II", 0xE1, 1, 0, a.current, 0, 2, 1 - a.current, 1, 0, 1, 0x8000, 0x108000, 0, 0, *extra[0], *extra[1], *extra[2], 0)
img[0x1000:0x1000 + len(cfg)] = cfg
fw = z.read(pre + parts["fw"]["src"]); img[0x8000:0x8000 + len(fw)] = fw
golden = open(f"{HOME}/rehearsal/golden/rig-stock-clean-2MiB.bin", "rb").read()
img[0xBB000:0xFB000] = golden[0xBB000:0xFB000]
slot = open(a.slot_image, "rb").read(); img[0x108000:0x108000 + len(slot)] = slot
img[0x1FC000:0x1FC000 + 128] = z.read(pre + parts["sys_params"]["src"])

image = subprocess.check_output(["docker", "inspect", "esphome", "--format", "{{.Config.Image}}"], text=True).strip()
gid = subprocess.check_output(["getent", "group", "dialout"], text=True).split(":")[2]
subprocess.run(["docker", "rm", "-f", "stub-capture"], capture_output=True)
if subprocess.run([os.path.join(os.path.dirname(os.path.abspath(__file__)), "rig_guard.sh")]).returncode: sys.exit(1)
with tempfile.TemporaryDirectory() as tmp:
    os.chmod(tmp, 0o755); open(f"{tmp}/i.bin", "wb").write(img); os.chmod(f"{tmp}/i.bin", 0o644)
    def esptool(*args, check=True):
        r = subprocess.run(["docker", "run", "--rm", "--user", "1000:1000", "--group-add", gid, "--device", TTY, "-v", f"{tmp}:/img:ro", "--entrypoint", "python3",
                            image, "-m", "esptool", "--port", TTY, "--baud", "460800", *args], capture_output=True, text=True)
        if check and r.returncode: sys.exit(f"esptool failed: {r.stdout[-200:]}{r.stderr[-200:]}")
    esptool("erase-flash"); esptool("--after", "no-reset", "write-flash", "--flash-mode", "dio", "--flash-freq", "40m", "--flash-size", "2MB", "0x0", "/img/i.bin")
    subprocess.check_call(["docker", "run", "-d", "--rm", "--name", "stub-capture", "-e", "BAUD=" + os.environ.get("BAUD", "115200"), "--user", "1000:1000", "--group-add", gid, "--device", TTY, "-v", f"{HERE}:/work",
                           "--entrypoint", "python3", image, "/work/tools/serial_capture.py", TTY, str(a.seconds), f"/work/logs/{a.name}.log"], stdout=subprocess.DEVNULL)
    import time; time.sleep(2); esptool("--after", "hard-reset", "chip-id", check=False)
subprocess.run(["docker", "wait", "stub-capture"], capture_output=True)
print(f"captured {a.seconds} s to logs/{a.name}.log")
