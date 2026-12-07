#!/usr/bin/env python3
"""Replace the dashboard_import URL compiled into a prebuilt bootstrap firmware.

The URL is a plain NUL-terminated string in flash, so a shorter (or equal) one can be written over
it, padded with NULs; the image keeps its size and ESPHome reads the new text (tested on the
rehearsal rig: the device advertised the patched URL over mDNS). Build the bootstrap with a
placeholder URL long enough for the longest real one (limit 255 characters), patch it per model,
and only then hash it into the slot image (mkslot.py does that).
Usage: patch_import_url.py --firmware in.bin --old <placeholder url> --new <url> -o out.bin
"""
import argparse, sys

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--firmware", required=True)
ap.add_argument("--old", required=True)
ap.add_argument("--new", required=True)
ap.add_argument("-o", "--output", required=True)
a = ap.parse_args()
d = bytearray(open(a.firmware, "rb").read())
old, new = a.old.encode(), a.new.encode()
if d.count(old + b"\0") != 1:
    sys.exit(f"the placeholder URL must occur exactly once, NUL terminated (found {d.count(old + b'\0')})")
if len(new) > len(old):
    sys.exit(f"new URL is {len(new)} characters, the placeholder only has room for {len(old)}")
i = d.find(old + b"\0")
d[i : i + len(old)] = new + b"\0" * (len(old) - len(new))
open(a.output, "wb").write(d)
print(f"{a.output}: URL patched at {i:#x} ({len(old)} -> {len(new)} characters)")
