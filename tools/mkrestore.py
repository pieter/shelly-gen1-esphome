#!/usr/bin/env python3
"""Build the image that takes a Shelly Gen1 from ESPHome back to the stock firmware.

Upload the result to the running ESPHome device like any ESPHome OTA image
(`esphome upload <config>.yaml --device <ip> --file restore-stock.bin`). ESPHome's
updater stages it, eboot copies it to flash and starts our stub from flash 0x1000. The
stub verifies the SHA-256 of what it carries, stages a copy outside the areas it is
about to overwrite, and writes the stock bootloader, an empty boot config, the stock
firmware and the factory filesystem. The board then resets and boots stock in its
first-run state (Wi-Fi setup access point).

Why the filesystem is part of it: ESPHome's updater stages the upload in the top of the
free flash below 1 MB, which is exactly where the stock firmware keeps its slot 0
filesystem. After any ESPHome OTA that filesystem is damaged and stock refuses to boot.

The stock parts are read from Shelly's official package (a local file); nothing of it is
redistributed. The first sector (eboot) is taken from an ESPHome firmware.bin so the
image starts with the bootloader the device already has.
"""
import argparse
import gzip
import json
import sys
import zipfile
import os

sys.path.insert(0, os.path.dirname(__file__))
import mkslot  # noqa: E402

SECTOR = mkslot.SECTOR
MODES = {"qio": 0, "qout": 1, "dio": 2, "dout": 3}
SIZES = {"512KB": 0x00, "256KB": 0x10, "1MB": 0x20, "2MB": 0x30, "4MB": 0x40}
FREQS = {"40m": 0x0, "26m": 0x1, "20m": 0x2, "80m": 0xF}
DEFAULT_STAGE = 0x100000
UPLOAD_LIMIT = 0xFB000   # ESPHome's updater stages its upload in the free flash below this address


class RestoreError(Exception):
    pass


def eboot_of(esphome_firmware: bytes) -> bytes:
    """The first sector of an ESPHome ESP8266 firmware.bin: the boot loader the device already has."""
    eboot = esphome_firmware[:SECTOR]
    if len(eboot) < SECTOR or eboot[0] != 0xE9 or esphome_firmware[SECTOR:SECTOR + 1] != b"\xe9":
        raise RestoreError("the ESPHome firmware does not look like an ESPHome ESP8266 firmware.bin (eboot + app)")
    return eboot


def segments_from_official(package, flash_params: str = "dio,2MB,40m") -> list:
    """Bootloader, blank boot config, stock firmware and factory filesystem from Shelly's official package
    (a path or a file object)."""
    z = zipfile.ZipFile(package)
    mf_name = next(n for n in z.namelist() if n.endswith("manifest.json"))
    prefix = mf_name.rsplit("manifest.json", 1)[0]
    parts = json.loads(z.read(mf_name))["parts"]

    boot = z.read(prefix + parts["boot"]["src"])
    fw = z.read(prefix + parts["fw"]["src"])
    fs = z.read(prefix + parts["fs"]["src"])
    blank_config = bytes([parts["boot_cfg"].get("fill", 0xFF)]) * parts["boot_cfg"]["size"]
    cfg_addr = parts["boot_cfg"]["addr"]
    if parts["boot"]["addr"] != 0 or len(boot) > SECTOR or cfg_addr % SECTOR or parts["fw"]["addr"] != 0x8000 \
            or parts["fs"]["addr"] != 0xBB000 or parts["fw"]["addr"] + len(fw) > 0xBB000:
        raise RestoreError("this model's flash layout is not the standard one (slot 0 at 0x8000, filesystem at 0xBB000); "
                           "not supported yet")
    assert len(fs) == parts["fs"]["fs_size"]

    # Shelly's rboot.bin ships with blank flash parameters in its header (0xFF 0xF0). Left like that
    # the SDK in the stock firmware takes the flash for a 512 KB part and saves its system
    # parameters at 0x7C000, inside the firmware. A flasher such as esptool patches them, so do we.
    mode, size, freq = flash_params.split(",")
    boot = bytearray(boot)
    boot[2], boot[3] = MODES[mode.lower()], SIZES[size] | FREQS[freq.lower()]
    boot = bytes(boot)

    segments = [
        (0, boot.ljust(SECTOR, b"\xff")),                  # bootloader
        (cfg_addr, blank_config),                          # blank boot config (rboot writes its defaults); at 0x1000 or 0x7000
        (parts["fw"]["addr"], fw),                         # stock firmware, slot 0
        (parts["fs"]["addr"], fs),                         # factory filesystem, slot 0
    ]
    segments.sort(key=lambda sg: sg[0])
    return segments


def segments_from_image(img: bytes) -> list:
    """A backup of the unit itself: bootloader and boot config sectors, then slot 0 and its filesystem as they were."""
    if len(img) < 0xFB000:
        raise RestoreError("the stock image must be a full flash image (at least 1 MB)")
    return [(0, img[:2 * SECTOR]), (0x8000, img[0x8000:0xFB000])]


def build_image(segments: list, esphome_firmware: bytes, stub: bytes, stage: int = DEFAULT_STAGE, dry_run: bool = False) -> tuple:
    """The file to upload through ESPHome's OTA: (image, payload)."""
    eboot = eboot_of(esphome_firmware)
    payload = mkslot.segmented_payload(stage, segments)
    # The staging copy must not touch a destination or the stock's reserved area.
    lo, hi = stage, stage + len(payload)
    for dest, blob in segments:
        end = dest + (len(blob) + SECTOR - 1) // SECTOR * SECTOR
        if lo < end and dest < hi:
            raise RestoreError(f"staging area {lo:#x}-{hi:#x} overlaps the segment at {dest:#x}")
    if hi > 0x1FB000:
        raise RestoreError("staging area reaches the rf_cal / sys_params sectors")
    flags = mkslot.FLAG_SEGMENTED | (mkslot.FLAG_DRY_RUN if dry_run else 0)
    try:
        slot = mkslot.build(stub, payload, flags)
    except SystemExit as e:
        raise RestoreError(f"stub rejected: {e}") from e
    return eboot + slot, payload


def upload_room(image: bytes, esphome_firmware: bytes) -> tuple:
    """(gzipped upload size, free space beside the running app), both in bytes. ESPHome's updater stages the
    gzipped upload in the free flash below 0xFB000, so the running app plus the upload must fit there."""
    gz = (len(gzip.compress(image, 9)) + SECTOR - 1) // SECTOR * SECTOR
    free = UPLOAD_LIMIT - (len(esphome_firmware) + SECTOR - 1) // SECTOR * SECTOR
    return gz, free


def report_size(output: str, image: bytes, payload: bytes, esphome_firmware: bytes, stage: int) -> None:
    gz, free = upload_room(image, esphome_firmware)
    print(f"upload: about {gz // 1024} KiB gzipped; free space beside the running {len(esphome_firmware) // 1024} KiB ESPHome app: {free // 1024} KiB")
    if gz > free:
        print("WARNING: too big for ESPHome's updater next to that app. Upload a smaller ESPHome firmware first "
              "(Wi-Fi + OTA only is about 300 KB), then build this image from that firmware.", file=sys.stderr)
    print(f"{output}: {len(image)} bytes (payload {len(payload)}; stage at {stage:#x})")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--official", help="Shelly's official package for this model (zip)")
    ap.add_argument("--from-image", help="alternative to --official: restore the first 1 MB of a full flash image you made yourself "
                    "(bootloader, boot config, slot 0 firmware and filesystem exactly as in the backup; private use, it contains Shelly's firmware)")
    ap.add_argument("--esphome-firmware", required=True, help="an ESPHome ESP8266 firmware.bin (for its eboot)")
    ap.add_argument("--stub", required=True, help="stub binary (build/stub.bin)")
    ap.add_argument("--flash-params", default="dio,2MB,40m", help="mode,size,frequency for the bootloader header")
    ap.add_argument("--stage", type=lambda x: int(x, 0), default=DEFAULT_STAGE, help="flash address for the staging copy")
    ap.add_argument("--dry-run", action="store_true", help="stub verifies and reports but writes nothing")
    ap.add_argument("-o", "--output", required=True)
    a = ap.parse_args()

    if bool(a.official) == bool(a.from_image):
        sys.exit("give exactly one of --official and --from-image")
    esphome_firmware = open(a.esphome_firmware, "rb").read()
    try:
        if a.from_image:
            segments = segments_from_image(open(a.from_image, "rb").read())
        else:
            segments = segments_from_official(a.official, a.flash_params)
        image, payload = build_image(segments, esphome_firmware, open(a.stub, "rb").read(), a.stage, a.dry_run)
    except RestoreError as e:
        sys.exit(str(e))
    open(a.output, "wb").write(image)
    report_size(a.output, image, payload, esphome_firmware, a.stage)


if __name__ == "__main__":
    main()
