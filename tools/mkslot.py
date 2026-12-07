#!/usr/bin/env python3
"""Assemble the slot image: stub image, padding, payload header, payload.

The stub is a plain 0xE9 ESP8266 image (rboot validates it by its XOR checksum
and ignores everything after the checksum byte). The payload header sits at a
fixed offset so the stub can find it without being patched:

    0x0000          stub image (header, IRAM/DRAM sections, checksum)
    BLOB_OFFSET     "SHFEBLOB", u32 version, u32 payload size, sha256(payload)
    BLOB_OFFSET+48  payload (the ESPHome firmware.bin; empty in the spikes)
"""
import argparse
import hashlib
import struct
import sys

BLOB_OFFSET = 0x4000
BLOB_MAGIC = b"SHFEBLOB"
BLOB_VERSION = 1


FLAG_DRY_RUN = 1


def build(stub: bytes, payload: bytes, flags: int = 0) -> bytes:
    if stub[0] != 0xE9:
        sys.exit("stub is not a plain ESP8266 image (first byte is not 0xE9)")
    if len(stub) > BLOB_OFFSET:
        sys.exit(f"stub is {len(stub)} bytes, larger than the {BLOB_OFFSET}-byte reserve")
    header = BLOB_MAGIC + struct.pack("<II", BLOB_VERSION | (flags << 8), len(payload)) + hashlib.sha256(payload).digest()
    image = stub.ljust(BLOB_OFFSET, b"\xff") + header + payload
    return image.ljust((len(image) + 3) & ~3, b"\xff")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stub", required=True)
    ap.add_argument("--payload", help="file to append (default: empty)")
    ap.add_argument("--dry-run", action="store_true", help="stub verifies and reports but writes nothing")
    ap.add_argument("-o", "--output", required=True)
    a = ap.parse_args()
    stub = open(a.stub, "rb").read()
    payload = open(a.payload, "rb").read() if a.payload else b""
    image = build(stub, payload, FLAG_DRY_RUN if a.dry_run else 0)
    open(a.output, "wb").write(image)
    print(f"{a.output}: {len(image)} bytes (stub {len(stub)}, payload {len(payload)})")


if __name__ == "__main__":
    main()
