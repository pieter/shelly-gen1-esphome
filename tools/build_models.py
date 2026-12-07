#!/usr/bin/env python3
"""Build tools/models.json (the per-model table) from Shelly's official Gen1 packages.

Reads the packages from a local directory (one <MODEL>.zip each, as published at
http://firmware.shelly.cloud/gen1/<MODEL>.zip) and keeps only facts: app name, chip,
flash layout. No firmware is copied. Usage: build_models.py <zip dir> -o tools/models.json
"""
import argparse, glob, json, os, zipfile

ap = argparse.ArgumentParser()
ap.add_argument("zipdir")
ap.add_argument("-o", "--output", required=True)
a = ap.parse_args()

models = {}
for path in sorted(glob.glob(os.path.join(a.zipdir, "*.zip"))):
    model = os.path.basename(path)[:-4]
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        models[model] = {"chip": "efr32", "supported": False, "reason": "Silicon Labs Gecko image, not an ESP"}
        continue
    mf = next(n for n in z.namelist() if n.endswith("manifest.json"))
    m = json.loads(z.read(mf))
    p = m["parts"]
    platform = m.get("platform", "")
    if platform != "esp8266":
        models[model] = {"app": m["name"], "chip": platform, "supported": False, "reason": f"{platform}: not an ESP8266 / rboot device"}
        continue
    entry = {
        "app": m["name"],
        "chip": "esp8266",
        "boot_cfg": p["boot_cfg"]["addr"],
        "fw": [p["fw"]["addr"], p["fw"]["addr1"]],
        "fs": [p["fs"]["addr"], p["fs"]["addr1"]],
        "fs_size": p["fs"]["fs_size"],
        "stock_build": m["build_id"],
        "supported": True,
    }
    if entry["fw"] != [0x8000, 0x108000]:
        entry["note"] = "non-standard flash layout (4 MB)"
    models[model] = entry
json.dump(models, open(a.output, "w"), indent=1, sort_keys=True)
open(a.output, "a").write("\n")
ok = [k for k, v in models.items() if v["supported"]]
print(f"{a.output}: {len(models)} models, {len(ok)} ESP8266")
