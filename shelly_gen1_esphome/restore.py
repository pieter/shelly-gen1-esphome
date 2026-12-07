"""Going back: build the image that takes a Shelly from ESPHome to its stock firmware, and upload it.

The image is uploaded to the running ESPHome device like any ESPHome OTA file; ESPHome's updater stages it, eboot
copies it to flash and starts the stub, which verifies and writes the stock bootloader, firmware and factory
filesystem. Stock comes back in its first-run state: it opens its own Wi-Fi network, the old Wi-Fi settings are gone
(unless the stock part came from a full backup of that unit, `--stock-image`). See tools/mkrestore.py and DESIGN.md.
"""
import io
import subprocess
import time
import urllib.error
import urllib.request
import zipfile

import mkrestore  # noqa: E402  (tools/, put on the path by the package)

from . import esphome_input, ota

# Shelly publishes one package per model. Its server speaks plain HTTP only (as the Shelly's own updater does) and
# gives no checksum or signature, so this download is as trustworthy as Shelly's own update.
OFFICIAL_URL = "http://firmware.shelly.cloud/gen1/{model}.zip"

# Outcomes of watch()
STOPPED, STOCK_ANSWERS, STOCK_NOT_SEEN, STILL_ESPHOME = "esphome-stopped", "stock-answers", "stock-not-seen", "still-esphome"


class RestoreFlowError(Exception):
    pass


def fetch_official(model: str, log=print) -> bytes:
    url = OFFICIAL_URL.format(model=model)
    log(f"downloading Shelly's official package: {url}")
    try:
        with urllib.request.urlopen(url, timeout=60) as r:
            data = r.read()
    except (OSError, urllib.error.URLError) as e:
        raise RestoreFlowError(f"could not download {url} ({e}); download it yourself and pass --stock-zip") from e
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise RestoreFlowError(f"{url} did not return a zip file; pass --stock-zip")
    return data


def segments(model: str, stock_zip: str | None, stock_image: str | None, log=print) -> list:
    """What to write back: from a full backup of this unit, a local official package, or a fresh download."""
    try:
        if stock_image:
            with open(stock_image, "rb") as f:
                return mkrestore.segments_from_image(f.read())
        if stock_zip:
            return mkrestore.segments_from_official(stock_zip)
        return mkrestore.segments_from_official(io.BytesIO(fetch_official(model, log)))
    except (OSError, zipfile.BadZipFile, KeyError, StopIteration) as e:
        raise RestoreFlowError(f"the stock firmware package is not usable: {e!r}") from e
    except mkrestore.RestoreError as e:
        raise RestoreFlowError(str(e)) from e


def build(parts: list, esphome_firmware: bytes, stub: bytes) -> bytes:
    try:
        image, _ = mkrestore.build_image(parts, esphome_firmware, stub)
    except mkrestore.RestoreError as e:
        raise RestoreFlowError(str(e)) from e
    return image


def room(image: bytes, esphome_firmware: bytes) -> tuple[int, int]:
    """(gzipped upload size, free space beside the running ESPHome app) in bytes."""
    return mkrestore.upload_room(image, esphome_firmware)


def upload(yaml: str, device: str, image_path: str, esphome: str | None = None, log=print) -> None:
    """`esphome upload` of the image to the running device; the config supplies its OTA settings and password."""
    try:
        cmd = esphome_input.find_esphome(esphome)
    except esphome_input.EsphomeError as e:
        raise RestoreFlowError(str(e)) from e
    log(f"uploading the restore image to {device} through ESPHome's OTA")
    r = subprocess.run([*cmd, "upload", yaml, "--device", device, "--file", image_path])
    if r.returncode:
        raise RestoreFlowError(f"esphome upload failed (exit {r.returncode}); nothing was changed on the Shelly "
                               "unless the upload had finished")


def watch(device: str, *, expect_stock: bool, api_port: int = ota.API_PORT, auth: str | None = None, log=print,
          left_timeout: float = 90, stock_timeout: float = 180) -> str:
    """After the upload: ESPHome should stop answering (the device restarts into the installer). With a stock
    part that carries the unit's own Wi-Fi settings, stock should then answer on the same address."""
    host, _ = ota.split_target(device)
    t0 = time.time()
    while ota.tcp_open(host, api_port):
        if time.time() - t0 > left_timeout:
            log(f"ESPHome still answers on {host}:{api_port} {left_timeout:.0f} s after the upload: the restore did not start")
            return STILL_ESPHOME
        time.sleep(1)
    log("ESPHome stopped answering: the Shelly is now writing the stock firmware (about a minute)")
    if not expect_stock:
        return STOPPED
    t1 = time.time()
    while time.time() - t1 < stock_timeout:
        try:
            info = ota.device_info(device, auth)
            log(f"the stock firmware answers: {info['type']}, {info.get('fw', '?')}")
            return STOCK_ANSWERS
        except ota.ShellyError:
            time.sleep(3)
    log(f"the stock firmware did not answer on {device} within {stock_timeout:.0f} s (its address may have changed)")
    return STOCK_NOT_SEEN
