#!/usr/bin/env python3
"""Build a stock-style OTA package that carries our slot image as the `fw` part.

Two ways:
  --model SHSW-25 (or --app switch25)   minimal package, no Shelly files needed. The
      stock updater accepts a hand-written manifest with the right app name, a `fw` part
      and a tiny `fs` part (verified on the rehearsal rig, see DESIGN.md).
  --official SHSW-25.zip                the official package with only the `fw` part replaced
      (read from a local file; this tool never redistributes it).
"""
import argparse
import hashlib
import json
import os
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
STAMP = (2026, 12, 7, 0, 0, 0)
VERSION = "2.0.0"   # any string other than the one the device runs; official packages all say 1.0


def minimal(app: str, version: str, image: bytes, fw_addrs=(0x8000, 0x108000), fs_addrs=(0xBB000, 0x1BB000)) -> tuple[str, dict, dict]:
    fs = b"\xff" * 16
    manifest = {
        "name": app,
        "version": version,
        "platform": "esp8266",
        # The 2019 firmware's updater rejects a manifest without these two (newer firmware ignores them).
        "build_id": "20260101-000000/shelly-gen1-esphome",
        "build_timestamp": "2026-01-01T00:00:00Z",
        "parts": {
            "fw": {"src": f"{app}.bin", "size": len(image), "cs_sha1": hashlib.sha1(image).hexdigest()},
            "fs": {"src": "fs.bin", "size": len(fs), "cs_sha1": hashlib.sha1(fs).hexdigest()},
        },
    }
    # All four addresses, always. The updater needs them when the package has to land in slot 0 (a unit that was
    # ever updated through Shelly's updater runs from slot 1) and on the 4 MB layout; but they must be given for the
    # fw part and the fs part together: with only some of them the updater downloads the package and then does not
    # install it, or rejects it (Uni, Bulb Duo). Tested on the bench, see DESIGN.md.
    manifest["parts"]["fw"].update(addr=fw_addrs[0], addr1=fw_addrs[1])
    manifest["parts"]["fs"].update(addr=fs_addrs[0], addr1=fs_addrs[1])
    return f"{app}-{version}/", manifest, {f"{app}.bin": image, "fs.bin": fs}


def from_official(path: str, version: str, build_id: str, image: bytes) -> tuple[str, dict, dict]:
    src = zipfile.ZipFile(path)
    mf_name = next(n for n in src.namelist() if n.endswith("manifest.json"))
    manifest = json.loads(src.read(mf_name))
    app = manifest["name"]
    fw = manifest["parts"]["fw"]
    fw["size"] = len(image)
    fw["cs_sha1"] = hashlib.sha1(image).hexdigest()
    fw["cs_sha256"] = hashlib.sha256(image).hexdigest()
    manifest["version"] = version
    manifest["build_id"] = build_id
    files = {}
    for part in manifest["parts"].values():
        name = part.get("src")
        if name and name != fw["src"]:
            files[name] = src.read(mf_name.rsplit("manifest.json", 1)[0] + name)
    files[fw["src"]] = image
    return f"{app}-{version}/", manifest, files


def write_zip(out: str, prefix: str, manifest: dict, files: dict) -> None:
    # The updater streams the zip: manifest first, then the files in the order of the manifest's
    # parts (some models, e.g. Uni and Bulb Duo, reject the other order), stored not compressed.
    order = [p["src"] for p in manifest["parts"].values() if p.get("src") in files]
    order += sorted(n for n in files if n not in order)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        z.writestr(zipfile.ZipInfo(prefix + "manifest.json", STAMP), json.dumps(manifest, indent=2))
        for name in order:
            z.writestr(zipfile.ZipInfo(prefix + name, STAMP), files[name])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--slot-image", required=True, help="output of mkslot.py")
    ap.add_argument("--model", help="Shelly model code, e.g. SHSW-25 (looked up in models.json)")
    ap.add_argument("--app", help="app name, e.g. switch25 (the User-Agent of a Shelly's updater starts with it)")
    ap.add_argument("--official", help="official package to take the manifest from (alternative to --model/--app)")
    ap.add_argument("--version", default="2.0.0", help="must differ from the version the device runs")
    ap.add_argument("--build-id", default="shelly-gen1-esphome")
    ap.add_argument("-o", "--output", required=True)
    a = ap.parse_args()

    image = open(a.slot_image, "rb").read()
    if a.official:
        prefix, manifest, files = from_official(a.official, a.version, a.build_id, image)
    else:
        app = a.app
        fw_addrs, fs_addrs = (0x8000, 0x108000), (0xBB000, 0x1BB000)
        if a.model:
            entry = json.load(open(os.path.join(HERE, "models.json"))).get(a.model)
            if entry and entry.get("supported"):
                fw_addrs, fs_addrs = tuple(entry["fw"]), tuple(entry["fs"])
        if not app:
            if not a.model:
                sys.exit("give --model, --app or --official")
            entry = json.load(open(os.path.join(HERE, "models.json"))).get(a.model)
            if not entry or not entry.get("supported"):
                sys.exit(f"{a.model}: {'unknown model' if not entry else entry['reason']}")
            app = entry["app"]
        prefix, manifest, files = minimal(app, a.version, image, fw_addrs, fs_addrs)
    write_zip(a.output, prefix, manifest, files)
    print(f"{a.output}: app {manifest['name']}, version {manifest['version']}, fw part {len(image)} bytes")


if __name__ == "__main__":
    main()
