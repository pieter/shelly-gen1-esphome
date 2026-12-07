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


def patch(data: bytes, old: str, new: str) -> bytes:
    """Return data with the NUL-terminated string `old` replaced by `new` (shorter or equal, NUL padded)."""
    o, n = old.encode(), new.encode()
    if data.count(o + b"\0") != 1:
        raise ValueError(f"the placeholder URL must occur exactly once, NUL terminated (found {data.count(o + b'\0')})")
    if len(n) > len(o):
        raise ValueError(f"new URL is {len(n)} characters, the placeholder only has room for {len(o)}")
    i = data.find(o + b"\0")
    return data[:i] + n + b"\0" * (len(o) - len(n)) + data[i + len(o):]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--firmware", required=True)
    ap.add_argument("--old", required=True)
    ap.add_argument("--new", required=True)
    ap.add_argument("-o", "--output", required=True)
    a = ap.parse_args()
    try:
        out = patch(open(a.firmware, "rb").read(), a.old, a.new)
    except ValueError as e:
        sys.exit(str(e))
    open(a.output, "wb").write(out)
    print(f"{a.output}: URL patched ({len(a.old)} -> {len(a.new)} characters)")


if __name__ == "__main__":
    main()
