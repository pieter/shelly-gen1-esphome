#!/usr/bin/env python3
"""Build a stock-style OTA package: the official package with the firmware part
replaced by our slot image.

Only the `fw` part changes (file, size, checksums). Bootloader, boot config,
filesystem, calibration data and the app name stay exactly as Shelly ships them,
which is what the stock updater expects. The official package is read from a
local file; this tool never redistributes it.
"""
import argparse
import hashlib
import json
import sys
import zipfile


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--official", required=True, help="Shelly's official package (zip)")
    ap.add_argument("--slot-image", required=True, help="output of mkslot.py")
    ap.add_argument("--version", default="0.0.1")
    ap.add_argument("--build-id", default="shelly-gen1-esphome-spike")
    ap.add_argument("-o", "--output", required=True)
    a = ap.parse_args()

    src = zipfile.ZipFile(a.official)
    mf_name = next(n for n in src.namelist() if n.endswith("manifest.json"))
    manifest = json.loads(src.read(mf_name))
    app = manifest["name"]
    prefix = f"{app}-{a.version}/"
    fw = manifest["parts"]["fw"]
    fw_file = fw["src"]

    image = open(a.slot_image, "rb").read()
    fw["size"] = len(image)
    fw["cs_sha1"] = hashlib.sha1(image).hexdigest()
    fw["cs_sha256"] = hashlib.sha256(image).hexdigest()
    manifest["version"] = a.version
    manifest["build_id"] = a.build_id

    files = {"manifest.json": json.dumps(manifest, indent=2).encode()}
    for part in manifest["parts"].values():
        name = part.get("src")
        if name and name != fw_file:
            files[name] = src.read(mf_name.rsplit("manifest.json", 1)[0] + name)
    files[fw_file] = image

    # The updater streams the zip: manifest first, files stored (not compressed),
    # the same order and method as the official packages.
    order = ["manifest.json"] + sorted(n for n in files if n != "manifest.json")
    with zipfile.ZipFile(a.output, "w", zipfile.ZIP_STORED) as out:
        for name in order:
            out.writestr(zipfile.ZipInfo(prefix + name, (2026, 12, 6, 0, 0, 0)), files[name])
    print(f"{a.output}: app {app}, fw part {len(image)} bytes, sha1 {fw['cs_sha1'][:12]}...")


if __name__ == "__main__":
    main()
