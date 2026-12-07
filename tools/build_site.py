#!/usr/bin/env python3
"""Build the website: one OTA package per publishable model, the landing page, checksums.

For every model in tools/model_info.json that is not excluded, this patches the model's adoption
URL (models/<MODEL>.yaml if the repository has one, else models/generic.yaml) into the compiled
bootstrap firmware, wraps it in the stub's slot image and in a minimal stock-style package, and
verifies the result. Nothing from Shelly is used or redistributed.

Usage: build_site.py --stub build/stub.bin --bootstrap firmware.bin --repo owner/name
                     --domain shelly.example.org -o dist
"""
import argparse, hashlib, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import mkpackage, mkslot, patch_import_url, verify_package  # noqa: E402

VERSION = mkpackage.VERSION


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stub", required=True)
    ap.add_argument("--bootstrap", required=True, help="compiled bootstrap firmware.bin (with the placeholder URL)")
    ap.add_argument("--repo", required=True, help="owner/name of the GitHub repository holding models/*.yaml")
    ap.add_argument("--ref", default="main")
    ap.add_argument("--domain", required=True)
    ap.add_argument("-o", "--output", required=True)
    a = ap.parse_args()

    stub = open(a.stub, "rb").read()
    bootstrap = open(a.bootstrap, "rb").read()
    placeholder = open(os.path.join(ROOT, "bootstrap", "PLACEHOLDER_URL")).read().strip()
    models = json.load(open(os.path.join(HERE, "models.json")))
    info = json.load(open(os.path.join(HERE, "model_info.json")))
    os.makedirs(a.output, exist_ok=True)

    packages, failed = {}, False
    for model, meta in sorted(info.items()):
        if meta["status"] == "excluded":
            continue
        have_yaml = os.path.exists(os.path.join(ROOT, "models", f"{model}.yaml"))
        url = f"github://{a.repo}/models/{model if have_yaml else 'generic'}.yaml@{a.ref}"
        entry = models[model]
        payload = patch_import_url.patch(bootstrap, placeholder, url)
        slot = mkslot.build(stub, payload, 0)
        prefix, manifest, files = mkpackage.minimal(meta["app"], VERSION, slot, tuple(entry["fw"]), tuple(entry["fs"]))
        path = os.path.join(a.output, f"{model}.zip")
        mkpackage.write_zip(path, prefix, manifest, files)
        problems = verify_package.verify(path, meta["app"], url)
        if problems:
            failed = True
            print(f"{model}: PROBLEMS: {problems}", file=sys.stderr)
        data = open(path, "rb").read()
        packages[model] = {
            "file": f"{model}.zip", "app": meta["app"], "name": meta["name"], "status": meta["status"], "real": bool(meta.get("real")),
            "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
            "boot_config": f"{entry['boot_cfg']:#x}", "adoption_yaml": f"models/{model if have_yaml else 'generic'}.yaml",
        }
    if failed:
        sys.exit("package verification failed")

    site = {"domain": a.domain, "repo": a.repo, "bootstrap_sha256": hashlib.sha256(bootstrap).hexdigest(),
            "stub_sha256": hashlib.sha256(stub).hexdigest(), "eboot_sha256": hashlib.sha256(bootstrap[:4096]).hexdigest(),
            "packages": packages}
    json.dump(site, open(os.path.join(a.output, "packages.json"), "w"), indent=1, sort_keys=True)
    with open(os.path.join(a.output, "SHA256SUMS"), "w") as f:
        for model, p in sorted(packages.items()):
            f.write(f"{p['sha256']}  {p['file']}\n")
    open(os.path.join(a.output, "stub.bin"), "wb").write(stub)   # for `shelly-esphome` (the stub_sha256 above is its checksum)
    # The boot loader sector of an ESPHome ESP8266 firmware (the first sector of the bootstrap build): the restore image
    # built in the browser starts with it when the user does not give their own firmware.bin.
    eboot = bootstrap[:4096]
    assert eboot[0] == 0xE9 and bootstrap[0x1000] == 0xE9, "the bootstrap is not an ESPHome ESP8266 firmware.bin (eboot + app)"
    open(os.path.join(a.output, "eboot.bin"), "wb").write(eboot)
    template = open(os.path.join(ROOT, "site", "index.html")).read().replace(
        "/*RESTORE_JS*/", open(os.path.join(ROOT, "site", "restore.js")).read())
    open(os.path.join(a.output, "index.html"), "w").write(
        template.replace("/*PACKAGES_JSON*/null", json.dumps(site, sort_keys=True)).replace("__DOMAIN__", a.domain).replace("__REPO__", a.repo))
    open(os.path.join(a.output, "CNAME"), "w").write(a.domain + "\n")
    open(os.path.join(a.output, ".nojekyll"), "w").close()
    counts = {s: sum(1 for p in packages.values() if p["status"] == s) for s in ("verified", "untested")}
    print(f"{a.output}: {len(packages)} packages ({counts['verified']} verified, {counts['untested']} untested), all verified")


if __name__ == "__main__":
    main()
