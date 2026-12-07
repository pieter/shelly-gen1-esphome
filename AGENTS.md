# Guidance for agents working on or with this repository

## What this is
A converter from Shelly Gen1 (ESP8266, rboot, Mongoose OS) to ESPHome in one stock-updater OTA, plus the way back.
Read `README.md` first, then `DESIGN.md` (verified facts, what each test showed, open questions). Do not re-derive
what DESIGN.md already records; inspect live state before acting on a device.

## Converting a device (as an agent)
1. Get the model code: `curl http://<ip>/shelly` (field `type`, e.g. `SHSW-25`). Check it is listed in
   `http://shelly.frim.nl/packages.json` with status `verified` or `untested` (never `excluded`).
2. Check the stock firmware is one that was tested (1.10 to 1.14, or the 2019 factory build; otherwise let the Shelly update itself first) (`fw` in the same reply) and that the device is mains powered.
3. Trigger: `curl "http://<ip>/ota?url=http://shelly.frim.nl/<MODEL>.zip"` (the stock updater needs plain HTTP; if the
   device has a login, add `-u user:pass`). Then poll `http://<ip>/shelly`: it disappears for about a minute. Success is
   an access point `Shelly Setup` and, once the owner entered Wi-Fi, an mDNS `_esphomelib._tcp` service named
   `shelly-<mac>`. Until then the device is unchanged if the request fails.
4. Ask the owner before converting a real device; converting replaces the firmware. Going back needs a computer and
   Shelly's official package (README, "Going back").

## Converting a device with your own firmware (as an agent)
`shelly-esphome` (package `shelly_gen1_esphome/`, `uvx --from git+https://github.com/pieter/shelly-gen1-esphome
shelly-esphome --help`) does steps 1 to 3 above and more: it reads the model from the device, wraps an ESPHome
`firmware.bin` (`--bin`) or a compiled YAML (`--yaml`) in the stub with a prebuilt (default), given (`--stub`) or
locally built (`--build-stub`) stub, writes a zip (`--zip`) and/or serves it and triggers the stock updater (`--flash IP`).
It asks before flashing; without a terminal it needs `--yes`, which is the owner's decision, not yours (step 4 above
applies). Exit code 0 means ESPHome answered on port 6053; 3 to 5 are explained by `--help`.
`--restore` goes back to stock: `--model` is required (an ESPHome device cannot say which Shelly it is), `--yaml`/`--bin` is
the ESPHome firmware running now, the official package comes from `firmware.shelly.cloud` (plain HTTP, no checksum) or
`--stock-zip`, a full backup of the unit works as `--stock-image`, and `--flash IP` needs `--yaml` because it runs
`esphome upload`. The restore image contains Shelly's firmware: never commit or publish it.

## Working on the code
- Host tests (no device): `LOCAL=1 test/run_host_tests.sh`. Everything in `stub/core.c` must keep passing there.
- The command's tests need no device: `python3 -m unittest discover -s test -p 'test_*.py'` (a fake Shelly serves
  `/shelly` and `/ota`). The stub-build test runs only where the ESP8266 compiler is (the ESPHome container, CI). The
  command imports `tools/*.py` by putting that directory on `sys.path` (`shelly_gen1_esphome/__init__.py`); `pyproject.toml`
  force-includes the files it needs in the wheel. If `stub/` gains a file the stub build needs, add it there and to
  `stubbuild.py`, or `--build-stub` breaks in an installed copy (this happened once with `sha256.h`).
- `site/restore.js` is a JavaScript port of `tools/mkrestore.py` and `tools/mkslot.py` (the page builds the restore image
  from a dropped Shelly package in the browser; build_site.py inlines it and publishes `eboot.bin`, the boot loader sector
  of the bootstrap build). Change the image format in all of them: `test/test_site_restore.py` and `test/test_site_page.py`
  (they need node; `NODE_CMD` overrides it) compare the browser's bytes with the Python tool's. Plain-HTTP pages have no
  `crypto.subtle`, hence the SHA-256 in restore.js.
- The stub banner carries a fixed `STUB_VERSION`, not `__DATE__`/`__TIME__`, so the same sources build to the same bytes
  (CI compares `scripts/build_stub.sh` with `stubbuild.py`). Do not put timestamps back; bump the string when the
  stub's behaviour changes.
- Build everything: see "Build and test without any device" in `README.md`; `tools/verify_package.py` checks a package
  without a device. CI (`.github/workflows/site.yml`) does the same and publishes `dist/` to GitHub Pages.
- `scripts/` (flashing model layouts, forward and restore tests, manifest probing) need the author's bench: a spare
  ESP8266 on a serial port. Do not run them elsewhere without reading them; they erase flash.
- Package facts that were found by testing and must not be "simplified" (details in DESIGN.md): the manifest needs
  `name` (the model's app name, which is also the first token of the updater's User-Agent; the 2019 firmware sends no
  User-Agent), `version`, `platform`, `build_id` and `build_timestamp` (the 2019 firmware's updater rejects the package
  without them), a `fw` part and a tiny `fs` part with `cs_sha1`; the `fw` and `fs` parts both carry `addr` and `addr1` (all four, always: needed when the package lands in slot 0, and half of them breaks it); the zip
  lists manifest, fw file, fs file in that order; the updater reads plain HTTP only, needs `Content-Length`, accepts 200
  or 206, follows redirects, rejects chunked and `https://`.
- The packages must never contain Shelly firmware, Wi-Fi credentials or anything private. `tools/verify_package.py` and
  the build check structure; check secrets yourself before publishing anything.
- After adding a file to `models/`, an ESPHome that cloned this repository within the last day (`refresh: 1d`) does not see it
  and says "does not exist in repository": remove that one directory under `/config/.esphome/packages/` (it is only a cache).
- Licence: MIT for everything in this repository (`LICENSE`), with credits and the GPL source offer for the ESPHome firmware
  inside the packages in `NOTICE.md`. Keep it that way: no GPL or otherwise copyleft code in the repository (the stub must
  stay free of ESPHome code), and add third-party code or data to `NOTICE.md` when it comes in.
- Do not commit secrets, golden flash images or logs (`.gitignore` covers `build/`, `logs/`, `dist/`, `*.zip`, `*.bin`).
- Status per model lives in `tools/model_info.json` (`verified` = converted on the bench; `real: true` = also tried on a
  real device, which the site and README show separately). Change either only with test evidence recorded in DESIGN.md.
