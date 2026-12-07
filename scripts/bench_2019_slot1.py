#!/usr/bin/env python3
"""Bench: put the 2019 firmware in slot 1 and boot it from there (the unit as if its last update had landed in slot 1).
Starts from the private image of the real unit (old bootloader, 2019 firmware, its Wi-Fi filesystem), copies slot 0 and its
filesystem to slot 1 and its filesystem, erases slot 0 and its filesystem, and points the boot config at slot 1.
Then writes it to the bench board (MAC guard) and waits for the firmware to answer. Bench only.
"""
import hashlib, os, struct, subprocess, sys
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); HOME = os.path.expanduser("~")
src = open(f"{HOME}/rehearsal/real-shelly-pristine/old-configured-2MiB.bin", "rb").read()
img = bytearray(src)
SLOT0, SLOT1, FS0, FS1, SLOT, FS = 0x8000, 0x108000, 0xBB000, 0x1BB000, 0xB3000, 0x40000
img[SLOT1:SLOT1 + SLOT] = src[SLOT0:SLOT0 + SLOT]
img[FS1:FS1 + FS] = src[FS0:FS0 + FS]
img[SLOT0:SLOT0 + SLOT] = b"\xff" * SLOT
img[FS0:FS0 + FS] = b"\xff" * FS
cfg = bytearray(img[0x1000:0x1000 + 80])
cfg[3] = 1      # current_rom
cfg[6] = 0      # previous_rom
cfg[7] = cfg[8] = cfg[9] = 0   # is_first_boot, boot_attempts, fw_updated
img[0x1000:0x1000 + 80] = cfg
out = f"{HOME}/rehearsal/real-shelly-pristine/old-2019-in-slot1-2MiB.bin"
open(out, "wb").write(img); os.chmod(out, 0o600)
f = struct.unpack('<BBBBBBBBBBxx4I4I4I4II', bytes(cfg))
print(f"built {out}: current {f[3]}, roms {[hex(x) for x in f[10:12]]}, slot 0 erased, slot 1 firmware identical to the original slot 0: {img[SLOT1:SLOT1 + 0x9B000] == src[SLOT0:SLOT0 + 0x9B000]}")
r = subprocess.run([sys.executable, f"{HERE}/scripts/rig_flash_image.py", out], capture_output=True, text=True)
print((r.stdout + r.stderr).strip().splitlines()[-1] if (r.stdout + r.stderr).strip() else "no output")
sys.exit(r.returncode)
