#!/usr/bin/env python3
"""Fixtures for the host test: synthetic ESPHome-like payloads and slot images."""
import hashlib, os, random, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import mkslot

out = sys.argv[1]
os.makedirs(out, exist_ok=True)
rng = random.Random(1234)

def payload(n):
    b = bytearray(rng.getrandbits(8) for _ in range(n))
    b[0] = 0xE9            # eboot image header
    b[0x1000] = 0xE9       # app image header
    return bytes(b)

fake_stub = bytes([0xE9, 2]) + bytes(782)
for name, n in (("even", 5 * 4096 + 4096 * 20), ("odd", 123456 + 8)):
    p = payload(n)
    open(f"{out}/payload_{name}.bin", "wb").write(p)
    open(f"{out}/slot_{name}.bin", "wb").write(mkslot.build(fake_stub, p))
    open(f"{out}/slot_{name}_dry.bin", "wb").write(mkslot.build(fake_stub, p, mkslot.FLAG_DRY_RUN))
print("fixtures written to", out)

# Restore fixtures (standalone, segmented): eboot sector + stub at 0x1000 + blob at 0x5000.
def restore(name, stage=0x100000, segs=None, flags=mkslot.FLAG_SEGMENTED):
    if segs is None:
        boot = bytearray(rng.getrandbits(8) for _ in range(2320)); boot[0] = 0xE9
        fw = bytearray(rng.getrandbits(8) for _ in range(150000)); fw[0] = 0xE9
        fs = bytes(rng.getrandbits(8) for _ in range(0x40000))
        segs = [(0x0, bytes(boot).ljust(4096, b"\xff") + b"\xff" * 4096), (0x8000, bytes(fw)), (0xBB000, fs)]
    pay = mkslot.segmented_payload(stage, segs)
    img = bytes([0xE9]) + bytes(4095) + mkslot.build(fake_stub, pay, flags)
    open(f"{out}/{name}_payload.bin", "wb").write(pay)
    open(f"{out}/{name}_image.bin", "wb").write(img)

restore("restore")
restore("restore_dry", flags=mkslot.FLAG_SEGMENTED | mkslot.FLAG_DRY_RUN)
restore("restore_badstage", stage=0xB0000)              # staging area overlaps a destination segment
restore("restore_nostage", stage=0)                     # needed, but none given
restore("restore_overlap", segs=[(0x0, bytes([0xE9]) + bytes(8191)), (0x1000, bytes(4096))])
restore("restore_noboot", segs=[(0x8000, bytes([0xE9]) + bytes(8191))])   # nothing at flash 0
