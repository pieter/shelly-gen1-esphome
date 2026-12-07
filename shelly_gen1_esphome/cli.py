"""shelly-esphome: build the one-update package from your ESPHome firmware, and/or send it to a Shelly."""
import argparse
import hashlib
import json
import os
import sys
import tempfile
import urllib.request

from . import TOOLS_DIR, __version__, esphome_input, ota, restore, stubbuild

import mkpackage  # noqa: E402  (tools/, put on the path by the package)
import mkslot  # noqa: E402
import verify_package  # noqa: E402

DEFAULT_SITE = "https://shelly.frim.nl"
MAX_PAYLOAD = verify_package.FW_LIMIT - verify_package.BLOB_OFF - verify_package.BLOB_HDR
# Exit codes: 0 ESPHome is running (or the zip was written), 1 error, 2 usage, then the flash outcomes
EXIT = {ota.CONVERTED: 0, ota.LEFT_NETWORK: 3, ota.NOT_FETCHED: 4, ota.STILL_STOCK: 5,
        restore.STOPPED: 0, restore.STOCK_ANSWERS: 0, restore.STOCK_NOT_SEEN: 3, restore.STILL_ESPHOME: 5}

EPILOG = """\
examples:
  Make a package from a firmware you compiled (prebuilt stub downloaded from the site):
    shelly-esphome --bin firmware.bin --model SHSW-25 --zip shelly25.zip

  Compile a YAML and update the Shelly at 192.168.1.50 over the air (the model is read from the device):
    shelly-esphome --yaml kitchen.yaml --flash 192.168.1.50

  Inside the ESPHome container, with the stub built here from source instead of downloaded:
    shelly-esphome --yaml /config/kitchen.yaml --build-stub --flash 192.168.1.50

  Go back to the stock firmware: --yaml/--bin is the ESPHome firmware the Shelly runs now, --model is needed, and
  Shelly's official package is downloaded (or --stock-zip FILE):
    shelly-esphome --restore --model SHSW-25 --yaml /config/kitchen.yaml --flash 192.168.1.50
    shelly-esphome --restore --model SHSW-25 --bin firmware.bin --image restore-stock.bin

exit codes: 0 done (ESPHome answered / the restore started / the file is written), 1 error, 3 the Shelly took the
package and left the network but ESPHome (or, restoring from a backup, stock) did not answer (normal if the firmware
has no Wi-Fi settings), 4 the Shelly never fetched the package, 5 the Shelly stayed as it was (stock after a
conversion, ESPHome after a restore).
"""


class CliError(Exception):
    pass


def load_tables() -> tuple[dict, dict]:
    with open(os.path.join(TOOLS_DIR, "models.json")) as f:
        models = json.load(f)
    with open(os.path.join(TOOLS_DIR, "model_info.json")) as f:
        info = json.load(f)
    return models, info


def list_models() -> None:
    models, info = load_tables()
    print(f"{'model':<12} {'name':<18} status")
    for code in sorted(models):
        i, m = info.get(code, {}), models[code]
        status = i.get("status") or ("unsupported" if not m.get("supported", True) else "untested")
        if status == "verified" and i.get("real"):
            status = "verified (real device)"
        print(f"{code:<12} {i.get('name') or '':<18} {status}")


def resolve_model(code: str, log) -> dict:
    models, info = load_tables()
    if code not in models:
        raise CliError(f"unknown model code {code!r}; see --list-models")
    entry, meta = models[code], info.get(code, {})
    if meta.get("status") == "excluded":
        raise CliError(f"{code} is not supported: {meta.get('reason', 'excluded')}")
    if not entry.get("supported", True):
        raise CliError(f"{code} is not supported: {entry.get('reason') or entry.get('note') or 'unsupported layout'}")
    if meta.get("status") != "verified":
        log(f"note: {code} has not been tried on a real device or the bench; it shares the layout and updater of "
            "the tested models")
    return entry


def read_payload(a, log, limit: bool = True) -> tuple[bytes, str]:
    if a.yaml:
        try:
            path = esphome_input.compile_yaml(a.yaml, a.esphome, log)
        except esphome_input.EsphomeError as e:
            raise CliError(str(e)) from e
    else:
        path = a.bin
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        raise CliError(f"cannot read {path}: {e}") from e
    if len(data) < 0x2000 or data[0] != 0xE9 or data[0x1000] != 0xE9:
        raise CliError(f"{path} is not an ESPHome firmware.bin for an ESP8266 (expected the boot loader at 0 and the "
                       "app at 0x1000). Compile for `esp8266:` and use .esphome/build/<name>/.pioenvs/<name>/firmware.bin")
    if limit and len(data) > MAX_PAYLOAD:
        raise CliError(f"{path} is {len(data):,} bytes; the stock updater's slot allows at most {MAX_PAYLOAD:,}. "
                       "Remove components or use a smaller build")
    return data, path


def get_stub(a, log) -> tuple[bytes, str]:
    if a.stub:
        try:
            with open(a.stub, "rb") as f:
                return f.read(), f"file {a.stub}"
        except OSError as e:
            raise CliError(f"cannot read {a.stub}: {e}") from e
    if a.build_stub:
        try:
            data, cc = stubbuild.build()
        except stubbuild.BuildError as e:
            raise CliError(str(e)) from e
        return data, f"built from source with {cc}"
    site = a.site.rstrip("/")
    try:
        with urllib.request.urlopen(f"{site}/stub.bin", timeout=30) as r:
            data = r.read()
        want = a.stub_sha256
        if not want:
            with urllib.request.urlopen(f"{site}/packages.json", timeout=30) as r:
                want = json.load(r)["stub_sha256"]
    except (OSError, ValueError, KeyError) as e:
        raise CliError(f"could not download the prebuilt stub from {site} ({e}); use --stub FILE or --build-stub") from e
    if hashlib.sha256(data).hexdigest() != want.lower():
        raise CliError(f"the stub downloaded from {site} does not match its SHA-256 ({want})")
    return data, f"downloaded from {site}"


def build_package(stub: bytes, payload: bytes, entry: dict, out: str) -> None:
    try:
        slot = mkslot.build(stub, payload, 0)
    except SystemExit as e:
        raise CliError(f"stub rejected: {e}") from e
    prefix, manifest, files = mkpackage.minimal(entry["app"], mkpackage.VERSION, slot, tuple(entry["fw"]), tuple(entry["fs"]))
    mkpackage.write_zip(out, prefix, manifest, files)
    problems = verify_package.verify(out, entry["app"])
    if problems:
        raise CliError("the package failed its own check: " + "; ".join(problems))


def confirm(question: str) -> None:
    if sys.stdin.isatty():
        if input(f"{question}? [y/N] ").strip().lower() not in ("y", "yes"):
            raise CliError("cancelled")
    else:
        raise CliError(f"{question}: not asking (no terminal); add --yes to go ahead")


def run_restore(a, ap, log) -> int:
    if not a.model:
        ap.error("--model is needed with --restore (an ESPHome device cannot tell which Shelly it is)")
    if a.zip:
        ap.error("--zip is for the package that installs ESPHome; the restore image goes to --image")
    if not (a.image or a.flash):
        ap.error("give --image and/or --flash")
    if a.flash and not a.yaml:
        ap.error("--flash needs --yaml: `esphome upload` takes the device's OTA settings and password from its config")
    if a.stock_zip and a.stock_image:
        ap.error("--stock-zip and --stock-image are alternatives")
    if a.stub and a.build_stub:
        ap.error("--stub and --build-stub are alternatives")

    resolve_model(a.model, lambda m: None)   # refuses excluded and unsupported models
    if not (load_tables()[1].get(a.model) or {}).get("restore"):
        log(f"note: the restore has been tried on the bench for the Shelly 2.5, Shelly 1 and Plug S; {a.model} uses the same "
            "stub and layout rules")
    firmware, path = read_payload(a, log, limit=False)
    log(f"running:  {path} ({len(firmware):,} bytes), the ESPHome firmware now on the Shelly")
    try:
        parts = restore.segments(a.model, a.stock_zip, a.stock_image, log)
    except restore.RestoreFlowError as e:
        raise CliError(str(e)) from e
    stub, how = get_stub(a, log)
    log(f"stub:     {how}, sha256 {hashlib.sha256(stub).hexdigest()[:16]}...")
    try:
        image = restore.build(parts, firmware, stub)
    except restore.RestoreFlowError as e:
        raise CliError(str(e)) from e
    gz, free = restore.room(image, firmware)
    log(f"image:    {len(image):,} bytes, about {gz // 1024} KiB gzipped for the upload; {free // 1024} KiB free beside the running app")
    fits = gz <= free
    if not fits:
        msg = ("too big for ESPHome's updater next to the running app: first put a smaller ESPHome firmware on the Shelly "
               "(Wi-Fi and OTA only is about 300 KB), then build the image from that firmware")
        if a.flash:
            raise CliError(msg)
        log(f"warning: {msg}")

    with tempfile.TemporaryDirectory(prefix="shelly-esphome-") as tmp:
        out = os.path.join(tmp, f"restore-{a.model}.bin")
        if a.image:
            out = os.path.join(a.image, f"restore-{a.model}.bin") if os.path.isdir(a.image) else a.image
        with open(out, "wb") as f:
            f.write(image)
        if a.image:
            log(f"restore image: {out} (it contains Shelly's firmware: keep it private)")
        if not a.flash:
            return 0
        if not a.yes:
            confirm(f"Put the stock firmware back on the {a.model} at {a.flash}. The ESPHome firmware and its Wi-Fi settings "
                    "are removed and the Shelly starts its own Wi-Fi network")
        try:
            restore.upload(a.yaml, a.flash, out, a.esphome, log)
        except restore.RestoreFlowError as e:
            raise CliError(str(e)) from e
    result = restore.watch(a.flash, expect_stock=bool(a.stock_image), auth=a.auth, log=log)
    if result == restore.STOPPED:
        log("Join the Shelly's own Wi-Fi network (named after the model, shelly...-XXXXXX) to set up its Wi-Fi again.")
    return EXIT[result]


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="shelly-esphome", formatter_class=argparse.RawDescriptionHelpFormatter, epilog=EPILOG,
        description="Convert a Shelly Gen1 to ESPHome with one ordinary firmware update: build the package from "
                    "your ESPHome firmware, and/or send it to a Shelly over the air.")
    g = ap.add_argument_group("firmware (one of)")
    g.add_argument("--bin", metavar="FILE", help="an ESPHome firmware.bin for an ESP8266 (.esphome/build/<name>/.pioenvs/<name>/)")
    g.add_argument("--yaml", metavar="FILE", help="an ESPHome config: compiled with the esphome command found here (for example inside the ESPHome container)")
    g.add_argument("--esphome", metavar="CMD", help="the command to compile with (default: esphome on PATH, python -m esphome, or uvx esphome)")
    g = ap.add_argument_group("model")
    g.add_argument("--model", metavar="CODE", help="Shelly model code, e.g. SHSW-25 (not needed with --flash: the device is asked). See --list-models")
    g = ap.add_argument_group("stub (default: prebuilt, downloaded and checked against its published SHA-256)")
    g.add_argument("--stub", metavar="FILE", help="use this stub binary")
    g.add_argument("--build-stub", action="store_true", help="build the stub from source with the compiler ESPHome downloads (run where ESPHome is installed)")
    g.add_argument("--site", default=DEFAULT_SITE, metavar="URL", help=f"where the prebuilt stub comes from (default {DEFAULT_SITE})")
    g.add_argument("--stub-sha256", metavar="HEX", help="require this SHA-256 for the downloaded stub instead of the site's published one")
    g = ap.add_argument_group("output (at least one)")
    g.add_argument("--zip", metavar="PATH", help="write the OTA package here (a file name, or a directory)")
    g.add_argument("--flash", metavar="IP", help="update the Shelly at IP over the air: serve the package, trigger its stock updater, wait for ESPHome "
                   "(with --restore: upload the restore image to the ESPHome device at IP)")
    g.add_argument("--host", metavar="ADDR", help="the address the Shelly should download from (default: this machine's address towards the Shelly)")
    g.add_argument("--port", type=int, default=0, metavar="N", help="port to serve the package on (default: a free one)")
    g.add_argument("--auth", metavar="USER:PASS", default=os.environ.get("SHELLY_AUTH"), help="the Shelly's login, if set (or the SHELLY_AUTH environment variable)")
    g.add_argument("-y", "--yes", action="store_true", help="do not ask before replacing the Shelly's firmware")
    g = ap.add_argument_group("going back to stock (--restore): --bin/--yaml is then the ESPHome firmware the Shelly runs now")
    g.add_argument("--restore", action="store_true", help="build the image that puts the stock firmware back, instead of the package that installs ESPHome")
    g.add_argument("--stock-zip", metavar="FILE", help="Shelly's official package for the model (default: downloaded from firmware.shelly.cloud, plain HTTP like the Shelly's own updater)")
    g.add_argument("--stock-image", metavar="FILE", help="instead: a full flash backup of this unit (keeps its Wi-Fi settings; private, it contains Shelly's firmware)")
    g.add_argument("--image", metavar="PATH", help="write the restore image here (a file name, or a directory); with --flash it is uploaded by `esphome upload`, so --yaml is needed")
    ap.add_argument("--list-models", action="store_true", help="list the model codes and how well each is tested")
    ap.add_argument("--version", action="version", version=f"shelly-esphome {__version__}")
    return ap


def run(a, ap) -> int:
    log = print
    if a.list_models:
        list_models()
        return 0
    if bool(a.bin) == bool(a.yaml):
        ap.error("give exactly one of --bin and --yaml")
    if a.restore:
        return run_restore(a, ap, log)
    if a.stock_zip or a.stock_image or a.image:
        ap.error("--stock-zip, --stock-image and --image belong to --restore")
    if not (a.zip or a.flash):
        ap.error("give --zip and/or --flash")
    if a.stub and a.build_stub:
        ap.error("--stub and --build-stub are alternatives")
    if not a.model and not a.flash:
        ap.error("--model is needed (or --flash, which reads it from the device)")

    model = a.model
    if a.flash:
        try:
            dev = ota.device_info(a.flash, a.auth)
        except ota.ShellyError as e:
            raise CliError(str(e)) from e
        if model and model != dev["type"]:
            raise CliError(f"the device is a {dev['type']}, not a {model}")
        model = dev["type"]
        log(f"device:   {model} at {a.flash}, firmware {dev.get('fw', '?')}")
    entry = resolve_model(model, log)
    payload, path = read_payload(a, log)
    log(f"firmware: {path} ({len(payload):,} bytes)")
    stub, how = get_stub(a, log)
    log(f"stub:     {how}, sha256 {hashlib.sha256(stub).hexdigest()[:16]}...")

    with tempfile.TemporaryDirectory(prefix="shelly-esphome-") as tmp:
        out = os.path.join(tmp, f"{model}.zip")
        if a.zip:
            out = os.path.join(a.zip, f"{model}.zip") if os.path.isdir(a.zip) else a.zip
        build_package(stub, payload, entry, out)
        if a.zip:
            log(f"package:  {out} ({os.path.getsize(out):,} bytes)")
        if not a.flash:
            return 0
        if not a.yes:
            confirm(f"Replace the firmware of the {model} at {a.flash} with {os.path.basename(path)}. "
                    "Going back needs a computer")
        with open(out, "rb") as f:
            data = f.read()
        try:
            result = ota.flash(a.flash, f"{model}.zip", data, host=a.host, port=a.port, auth=a.auth, log=log)
        except ota.ShellyError as e:
            raise CliError(str(e)) from e
    if result == ota.LEFT_NETWORK:
        log("If your firmware has Wi-Fi settings, look for the device on your network (its address may have changed). "
            "If not, it opens an access point of its own.")
    return EXIT[result]


def main(argv=None) -> int:
    ap = parser()
    a = ap.parse_args(argv)
    try:
        return run(a, ap)
    except CliError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
