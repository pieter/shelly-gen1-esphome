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
