#!/usr/bin/env python3
"""Check an OTA package built by build_site.py / mkpackage.py without a device.

Verifies: zip layout (manifest first, then fw, then fs, stored), manifest fields the stock updater needs,
the fw part's SHA-1 against the manifest, the slot image (stub image header, payload header, SHA-256 of the
payload), and that the payload is an ESPHome ESP8266 firmware (eboot + app) with the expected import URL.
Usage: verify_package.py package.zip [--app switch25] [--import-url github://...]
"""
import argparse, hashlib, json, struct, sys, zipfile

BLOB_OFF, BLOB_HDR = 0x4000, 48
FW_LIMIT = 733168      # roms_sizes[0] on the Shelly 2.5 (0xB2FF0): the stock updater's firmware size limit


def verify(path: str, app: str | None = None, import_url: str | None = None) -> list:
    problems = []
    z = zipfile.ZipFile(path)
    names = z.namelist()
    if not names or not names[0].endswith("/manifest.json"):
        return ["manifest.json is not the first entry"]
    prefix = names[0][: -len("manifest.json")]
    if any(i.compress_type != zipfile.ZIP_STORED for i in z.infolist()):
        problems.append("entries are not stored (uncompressed)")
    m = json.loads(z.read(names[0]))
    if app and m.get("name") != app:
        problems.append(f"manifest name {m.get('name')!r}, expected {app!r}")
    if prefix != f"{m['name']}-{m['version']}/":
        problems.append(f"folder {prefix!r} does not match name-version")
    if m.get("platform") != "esp8266":
        problems.append("platform is not esp8266")
    for k in ("build_id", "build_timestamp"):
        if k not in m:
            problems.append(f"manifest lacks {k} (the 2019 firmware's updater rejects the package without it)")
    parts = m["parts"]
    for key in ("fw", "fs"):
        if not all(k in parts.get(key, {}) for k in ("addr", "addr1")):
            problems.append(f"{key} part lacks addr/addr1 (all four addresses are needed, see DESIGN.md)")
    if list(parts) != ["fw", "fs"]:
        problems.append(f"parts are {list(parts)}, expected ['fw', 'fs']")
    order = [n[len(prefix):] for n in names[1:]]
    if order != [parts["fw"]["src"], parts["fs"]["src"]]:
        problems.append(f"zip entries are {order}, expected fw file then fs file")
    for key, part in parts.items():
        data = z.read(prefix + part["src"])
        if len(data) != part["size"]:
            problems.append(f"{key}: size {len(data)} != manifest {part['size']}")
        if hashlib.sha1(data).hexdigest() != part["cs_sha1"]:
            problems.append(f"{key}: sha1 does not match the manifest")
    slot = z.read(prefix + parts["fw"]["src"])
    if len(slot) > FW_LIMIT:
        problems.append(f"slot image is {len(slot)} bytes, over the {FW_LIMIT} limit")
    if slot[0] != 0xE9:
        problems.append("stub image does not start with 0xE9")
    hdr = slot[BLOB_OFF : BLOB_OFF + BLOB_HDR]
    if hdr[:8] != b"SHFEBLOB":
        return problems + ["no SHFEBLOB header at 0x4000"]
    vf, size = struct.unpack("<II", hdr[8:16])
    payload = slot[BLOB_OFF + BLOB_HDR : BLOB_OFF + BLOB_HDR + size]
    if vf & 0xFF != 1 or len(payload) != size:
        problems.append("payload header version or size wrong")
    if hashlib.sha256(payload).digest() != hdr[16:48]:
        problems.append("payload SHA-256 does not match its header")
    if payload[0] != 0xE9 or payload[0x1000] != 0xE9:
        problems.append("payload is not eboot + app (0xE9 at 0 and 0x1000)")
    if import_url and import_url.encode() + b"\0" not in payload:
        problems.append("expected import URL not found in the payload")
    return problems


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("package")
    ap.add_argument("--app")
    ap.add_argument("--import-url")
    a = ap.parse_args()
    problems = verify(a.package, a.app, a.import_url)
    for p in problems:
        print("PROBLEM:", p)
    print(f"{a.package}: {'FAILED' if problems else 'ok'}")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
