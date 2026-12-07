# Shelly Gen1 to ESPHome

Turn a Shelly Gen1 into an ESPHome device with **one ordinary firmware update** from the Shelly's own web page.
No cable, no cloud account, no Mongoose OS in the middle. Going back to stock is one ESPHome OTA upload.

**To convert a device, open <http://shelly.frim.nl>**, pick the model, enter the Shelly's IP address and follow the page.
(The page is also served over HTTPS; the package download has to be plain HTTP, because the stock updater cannot do HTTPS.)

Want your own firmware, a command line, or to build every byte yourself? See
[Use your own firmware](#use-your-own-firmware-command-line). To go back to stock: [Going back](#going-back-to-the-stock-firmware).

> **Early release.** Converting replaces the firmware. Read [Going back](#going-back-to-the-stock-firmware) first, keep the
> device powered during the update, and note that it has no long-term track record yet.
> Not affiliated with Shelly or Allterco.

## Tested

| Where | What worked |
| --- | --- |
| **A real Shelly 2.5, on USB power** (factory firmware from August 2019, old bootloader) | Converted straight from the live site; Wi-Fi set up in the *Shelly Setup* portal; adopted in the ESPHome dashboard; full configuration installed over the air. Back to the 2019 firmware two ways (restore image through ESPHome OTA, and Shelly's own updater) and converted again each time. |
| **A second real Shelly 2.5, on mains** (the same 2019 firmware) | Converted from the live site, Wi-Fi set up in the portal, full configuration installed over the air. The power-meter chip reads the real mains voltage (about 237 V) and both relays switch on command (heard clicking). |
| **A real Shelly 1** (stock 1.6.2 from March 2020, old bootloader) | Converted from the live site and Wi-Fi set up in the portal. The unit ran from slot 1, so the package landed in slot 0 and the stub installed it: about 8 seconds on the unit's own serial log. This is the first real unit between the 2019 build and 1.10. |
| **Test bench, nine models** | Shelly 1, 1PM, 2.5, Plug S, Plug2, RGBW2, i3, Uni and Duo, on a D1 mini laid out like each model, from stock 1.14. |
| **Test bench, firmware** | Shelly 2.5 from stock 1.10, 1.11, 1.12, 1.13 and 1.14, and from the 2019 build in either of its two slots. |
| **Going back** | Verified for the Shelly 2.5, Shelly 1 and Plug S. On the 2.5 also through `shelly-esphome --restore`, from Shelly's package and from a full backup of the unit. |

Not tested: a relay switching a real load (on mains the relays click and the voltage reads right, but nothing was connected,
so the per-channel power and current readings are unchecked: the ESPHome device database says the 2.5's two channels
are swapped and one is inverted, which `models/SHSW-25.yaml` does not yet account for); the wall-switch inputs; stock builds
between the 2019 one and 1.10 other than 1.6.2; losing power during the
update (left out on purpose); the 17 other models in the list (same layout and updater, but no device); the Shelly 2, 1L,
Dimmer 2 and EM cannot run on a bare bench board. Measurements, limits and open questions: [DESIGN.md](DESIGN.md).

## How it works

1. The Shelly's stock updater (`http://<ip>/ota?url=...`) fetches a normal-looking package. Its `fw` part is our slot image:
   a tiny bare-metal **stub** (about 5 KB, ROM functions only) followed by the ESPHome firmware.
2. rboot starts the stub. It verifies the payload (SHA-256), installs ESPHome at flash 0 (eboot sector last) and resets.
   ESPHome starts in Wi-Fi setup mode (the `Shelly Setup` access point with a captive portal).
3. The firmware advertises a `dashboard_import` URL, so the ESPHome dashboard offers to **adopt** it and installs the full
   configuration for the model (`models/*.yaml`) over the air.

Set a login on the Shelly first (Settings, *Restrict login*): without one, any web page on your network can trigger its
updater. If nothing happens within a few minutes, the Shelly is unchanged: check the IP address and try again.

The packages contain no Shelly firmware: the stock updater only needs a manifest with the model's app name, an `fw` part
and a tiny `fs` part (DESIGN.md has exactly what it accepts per model).

## Use your own firmware (command line)

`shelly-esphome` builds the same one-update package from **your** ESPHome firmware and can send it to a Shelly over the
air. Python standard library only, so it also runs with the plain `python3` inside the ESPHome container.

```sh
# nothing to install with uv
uvx --from git+https://github.com/pieter/shelly-gen1-esphome shelly-esphome --help

# a firmware you compiled, to a zip (nothing is sent anywhere)
shelly-esphome --bin .esphome/build/kitchen/.pioenvs/kitchen/firmware.bin --model SHSW-25 --zip shelly25.zip

# compile a YAML and update the Shelly at 192.168.1.50 over the air (its model is read from the device)
shelly-esphome --yaml kitchen.yaml --flash 192.168.1.50
```

Pick one from each row; every combination works:

| | Options |
| --- | --- |
| **Firmware** | `--bin firmware.bin` (ESPHome's ESP8266 build), or `--yaml device.yaml` (compiled with the `esphome` found here, or `--esphome CMD`) |
| **Stub** | default: the prebuilt one from <https://shelly.frim.nl/stub.bin>, checked against the SHA-256 the site publishes; `--stub FILE`; or `--build-stub`, which compiles it from `stub/` with the compiler ESPHome downloads |
| **Output** | `--zip PATH` (a file or a directory), `--flash IP`, or both |
| **Model** | `--model SHSW-25` for a zip; with `--flash` the device is asked (`--list-models` shows the codes) |

`--flash` serves the package from this machine, triggers the Shelly's stock updater and waits until ESPHome answers.
It asks before replacing the firmware (`--yes` skips that) and refuses if `--model` does not match the device. The
Shelly has to reach this machine over plain HTTP: from a container use host networking, or `--host`/`--port`. If the
Shelly has a login set, pass `--auth user:password` (or `SHELLY_AUTH`).

### In the ESPHome container

```sh
docker exec -it esphome pip install https://github.com/pieter/shelly-gen1-esphome/archive/refs/heads/main.zip
docker exec -it esphome shelly-esphome --yaml /config/kitchen.yaml --build-stub --flash 192.168.1.50
```

`--build-stub` uses the ESP8266 compiler and esptool that ESPHome already has there, so nothing is downloaded from us
except the source. If ESPHome has never compiled for an ESP8266 on that machine, the compiler is not there yet:
`--yaml` fetches it, or compile any ESP8266 config once.

### Your firmware

- Build for `esp8266:` and give the command ESPHome's `firmware.bin` (it holds the boot loader in the first sector;
  an app-only file is rejected). It has to be under about 716 KB.
- The simplest YAML for a Shelly 2.5 pulls in the pin map from this repository, so no adoption step is needed:

  ```yaml
  packages:
    shelly: github://pieter/shelly-gen1-esphome/models/SHSW-25.yaml@main
  esphome:
    name: kitchen-shelly
  wifi:
    ssid: !secret wifi_ssid
    password: !secret wifi_password
  ```

  Without Wi-Fi settings the firmware opens the *Shelly Setup* access point instead, as in the web flow.
- Keep `ota: platform: esphome` so later updates work.

### If you do not want to trust our binaries

The only compiled pieces are the stub (about 560 lines of C in `stub/`, with host tests) and the first-boot firmware of
the web flow. With the command you need neither as a download: your firmware comes from your own YAML, and
`--build-stub` compiles the stub from source. The command prints the stub's SHA-256; a stub built with the same
compiler has the same bytes as the published `stub.bin`, so you can compare it with `sha256sum` or
`packages.json` (`stub_sha256`). The stub's SHA-256 check of the firmware guards against corruption, not against
someone swapping the whole package: the stock Shelly updater verifies nothing.

## Going back to the stock firmware

The site cannot offer the original firmware (it is Shelly's), but it builds the restore image from a copy you bring: drop
Shelly's package for your model (`<MODEL>.zip`), or a full flash backup of your unit, on the *Going back* card of
<http://shelly.frim.nl/#back>. The image is built in your browser and nothing is uploaded. Upload it to the ESPHome device
with `esphome upload your-device.yaml --device <ip> --file restore-<MODEL>.bin`. Drop your ESPHome `firmware.bin` along
with it to use its boot loader and check that the upload fits beside it (see the size note below).

Shelly's packages are at `http://firmware.shelly.cloud/gen1/<MODEL>.zip`, listed (all models, with versions) in
[Shelly's index](https://api.shelly.cloud/files/firmware); the card links to the right one for the model you pick.

The command does all of that in one go: it fetches the package from Shelly's own server (plain HTTP, like the Shelly's own
updater; Shelly publishes no checksum), builds the image and uploads it through ESPHome's normal OTA:

```sh
shelly-esphome --restore --model SHSW-25 --yaml kitchen.yaml --flash 192.168.1.50
```

`--yaml` is the config of the ESPHome firmware the Shelly runs now: the command compiles it (cached builds are quick) for
the boot loader and the size check, and `esphome upload` takes the OTA settings and password from it. Other ways in:

- `--bin firmware.bin --image restore-stock.bin` only writes the image; upload it yourself with
  `esphome upload kitchen.yaml --device <ip> --file restore-stock.bin`. The image contains Shelly's firmware: keep it private.
- `--stock-zip FILE` uses an official package you downloaded.
- `--stock-image FILE` restores a full flash backup you made of that unit (the first 1 MB): its Wi-Fi settings come back,
  and the command waits for stock to answer on the same address.

Stock otherwise comes back in its first-run state: it opens its own Wi-Fi network (`shelly…-XXXXXX`) and the old Wi-Fi
settings are gone. The upload (about 520 KiB gzipped) has to fit next to the running ESPHome app below 1 MB, so apps above
roughly 490 KB need a smaller firmware first; the command refuses instead of trying. Not supported for models with the
4 MB layout (Plug2). The pieces are `tools/mkrestore.py` and the stub, which the command calls.

## Repository

| Path | What |
| --- | --- |
| `stub/` | the stub: `core.c` (portable logic, unit-tested on the host), `stub.c` (ESP8266 ROM bindings), `sha256.c` |
| `shelly_gen1_esphome/` | the `shelly-esphome` command (`pyproject.toml`; reuses `tools/` and `stub/`) |
| `tools/` | `mkslot.py`, `mkpackage.py`, `mkrestore.py`, `patch_import_url.py`, `verify_package.py`, `build_site.py`, `build_models.py`; `models.json` (facts per model, from Shelly's manifests), `model_info.json` (names, test status, `real` for devices tried in hand) |
| `bootstrap/` | the generic first-boot ESPHome firmware (compiled once; the model's adoption URL is patched in per package) |
| `models/` | adoption packages the ESPHome dashboard includes; `generic.yaml` for models without a template |
| `site/` | landing page template; `restore.js` builds the restore image in the browser (a port of `mkrestore.py` and `mkslot.py`, checked byte for byte by the tests) |
| `test/` | host tests with a simulated NOR flash |
| `scripts/` | bench scripts for the author's test rig (D1 mini on a serial port): flashing a model layout, running forward and restore tests |
| `.github/workflows/site.yml` | CI: tests, compiles, builds and verifies all packages, publishes the site |
| `DESIGN.md` | verified facts, design, measurements, open questions |

Build and test without any device:

```sh
LOCAL=1 test/run_host_tests.sh
pip install esphome==2026.10.2 && (cd bootstrap && esphome compile shelly-gen1-bootstrap.yaml)   # also fetches the ESP8266 compiler
LOCAL=1 scripts/build_stub.sh stub stub.c core.c sha256.c
python3 tools/build_site.py --stub build/stub.bin --bootstrap "$(find bootstrap/.esphome -name firmware.bin | head -1)" \
        --repo pieter/shelly-gen1-esphome --domain shelly.frim.nl -o dist
python3 tools/verify_package.py dist/SHSW-25.zip --app switch25
```

For humans and agents alike: [AGENTS.md](AGENTS.md).

## Licence

MIT, see [LICENSE](LICENSE). The ESPHome firmware inside the packages is ESPHome's own, under its licences (GPL-3.0 for
its C++ runtime); the source, the credits and rboot's notice are in [NOTICE.md](NOTICE.md).
