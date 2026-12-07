# Shelly Gen1 to ESPHome in one OTA (working title)

Converts a Shelly Gen1 (ESP8266, rboot, Mongoose OS firmware) to ESPHome with a single
upload through the stock updater, and back again with a single ESPHome OTA upload.
No Mongoose OS in the converter, no second transfer, no network service while migrating.

Status: works on the rehearsal board (a D1 mini laid out like a Shelly 2.5, firmware
1.14.0) in both directions, and in the forward direction for nine ESP8266 models and stock
firmware 1.10 to 1.14 (see DESIGN.md for the matrix and what could not be tested). **Not yet tried on a real Shelly.** Power-cut behaviour is
untested. Design, measurements and open questions: [DESIGN.md](DESIGN.md).

## How it works

- `stub/`: a tiny bare-metal image (about 5 KB, ROM functions only) that travels inside a
  stock-style OTA package together with the ESPHome firmware. The stock updater writes it
  to the idle slot and rboot starts it. It verifies the payload (SHA-256), stages a copy
  if the install would overwrite it, installs the ESPHome image at flash 0 (eboot last)
  and resets through the hardware watchdog. `core.c` is portable and unit-tested on the
  host, `stub.c` binds it to the ESP8266 ROM.
- `tools/mkslot.py`, `tools/mkpackage.py`: build the slot image and the stock-style zip. The package
  needs no Shelly files: `--model SHSW-25` (or `--app switch25`) writes a minimal manifest from
  `tools/models.json`, which `tools/build_models.py` builds from the official manifests (facts only).
- `tools/mkrestore.py`: builds the image that goes back, uploaded as an ordinary ESPHome
  OTA. It carries the stub, the stock bootloader, firmware and factory filesystem.
  ESPHome's own OTA staging area destroys stock's filesystem, so a plain firmware
  restore does not boot; this one rewrites it. Stock comes back in its first-run state
  (Wi-Fi setup access point), so the Wi-Fi settings are not kept.
  A plain flash image without the stub (same parts, contiguous) also restored stock in
  one test, see DESIGN.md; the stub variant is the verified-safe one.
  Limit: the gzipped image (about 516 KiB) has to fit beside the running ESPHome app in
  the 1 MB map, so apps above roughly 490 KB need a smaller firmware first.

## Layout

| Path | What |
| --- | --- |
| `stub/` | stub (`core.c` logic, `stub.c` ROM bindings, `sha256.c`, `stub.ld`) |
| `tools/` | `mkslot.py`, `mkpackage.py`, `mkrestore.py`, `serial_capture.py` |
| `test/` | host tests with a simulated NOR flash (`run_host_tests.sh`) |
| `scripts/` | rig scripts: `build_stub.sh`, `ota_test.sh`, `restore_test.sh`, `rig_restore.sh`, `dump_state.sh` |
| `DESIGN.md` | verified facts, design, results, open questions |

The scripts assume the setup on `m`: the ESPHome container (it has the ESP8266
toolchain), the rig on `/dev/ttyUSB1` (never `ttyUSB0`, the Zigbee coordinator) and the
rehearsal files under `~/rehearsal/` (official package, golden flash image with the
Wi-Fi password; keep those private).

## Quick start (rehearsal board)

```sh
test/run_host_tests.sh                                  # unit tests, simulated flash
scripts/build_stub.sh stub stub.c core.c sha256.c       # build/stub.bin
python3 tools/mkslot.py --stub build/stub.bin --payload esphome-firmware.bin -o build/slot.bin
python3 tools/mkpackage.py --model SHSW-25 --slot-image build/slot.bin -o build/install.zip   # no Shelly files needed
scripts/rig_restore.sh                                  # board back to stock with Wi-Fi
scripts/ota_test.sh build/install.zip forward 100       # stock updater -> ESPHome
python3 tools/mkrestore.py --official SHSW-25.zip --esphome-firmware esphome-firmware.bin \
    --stub build/stub.bin -o build/restore-stock.bin
esphome upload device.yaml --device <ip> --file build/restore-stock.bin   # ESPHome -> stock
```

Give each package a version the stock updater has not seen; it ignores the running one.

## Licence

Undecided. Suggestion: GPL-3.0-or-later for the stub, MIT for the tools (ESPHome's C++
is GPLv3, its Python MIT; rboot is MIT and must be credited). Do not redistribute
Shelly's firmware.
