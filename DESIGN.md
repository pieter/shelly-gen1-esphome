# Shelly Gen1 → ESPHome in a single OTA (working title)

Status: working on the rehearsal rig in both directions (stock to ESPHome, and back
again through an ordinary ESPHome OTA), and on one real Shelly 2.5 (August 2019 factory
firmware) end to end over the air: converted from the live site, adopted, back to stock
two ways, converted again (see "The real Shelly 2.5, end to end" and "Landing slot and
the address fields"). A second real unit, on mains, was converted and adopted too (relays click,
the meter reads mains voltage; no load was connected). Not tried in a wall. Power-cut behaviour deliberately not tested
(the owner does not care about it for now).
Last updated 2026-12-07. "Verified facts" and "Results" were read from sources or
measured on the rig; "Recoverability" is still reasoning from the rboot source.

## Goal

One package, uploaded through the stock updater (`/ota?url=...`), converts a
Shelly Gen1 (ESP8266, rboot bootloader, Mongoose OS firmware) into an ESPHome
device (eboot bootloader). No Mongoose OS in the converter, no second transfer,
no network service while migrating. Later: an ESPHome external component that
builds the package as part of a normal compile.

## Verified facts

### Stock flash layout (Shelly 2.5, firmware 1.14.0, from the official package manifest)

| Part          | Address            | Notes                                              |
| ------------- | ------------------ | -------------------------------------------------- |
| `boot`        | `0x0`              | `rboot.bin`, 2,320 bytes, `update: False`           |
| `boot_cfg`    | `0x1000`           | blank (0xFF) in the factory image                  |
| `fw` slot 0   | `0x8000`           | 733,184 bytes before the slot's filesystem          |
| `fs` slot 0   | `0xBB000`          | 262,144 bytes                                      |
| `fw` slot 1   | `0x108000`         | 733,184 bytes before the slot's filesystem          |
| `fs` slot 1   | `0x1BB000`         | 262,144 bytes                                      |
| `rf_cal_data` | `0x1FB000`         | blank                                              |
| `sys_params`  | `0x1FC000`         | `esp_init_data_default_v08.bin`, 128 bytes          |

The stock firmware itself is 638,032 bytes, so that size is known to be accepted
by the stock updater. Sizes up to 733,184 bytes are plausible but unverified.
The bootloader header in the factory image has blank flash params (`0xFF 0xF0`);
the flashing tool must write them (we use DIO, 40 MHz, 2 MB).

### rboot (Cesanta fork `v1.2.1-cesanta1`)

Source: `cesanta/mongoose-os`, `platforms/esp8266/rboot/rboot/` (MIT, copy in
`~/rehearsal/reference/rboot-cesanta/`).

- Slot images are validated by `check_image()`: header magic `0xE9` (plain
  image) or `0xEA 0x04` (wrapped: 16-byte header with an irom0 section length,
  the irom0 section, then a plain image). The XOR checksum (seed `0xEF`) over
  all RAM sections must match the byte at the next 16-byte boundary. Data after
  the checksum byte is ignored. The irom0 section is not checksummed.
- `load_rom()` copies every section of the plain image to its load address with
  `SPIRead` + `ets_memcpy`, then jumps to the header's entry point.
- Boot config at `0x1000` (`rboot_config`: magic `0xE1`, version, mode,
  `current_rom`, `gpio_rom`, `count`, `previous_rom`, `is_first_boot`,
  `boot_attempts`, `fw_updated`, rom addresses and sizes, fs addresses and
  sizes). A blank or invalid config is rewritten with built-in defaults.
- First-boot logic (Cesanta addition): with `is_first_boot != 0` the first boot
  is "unconfirmed" (`boot_attempts` becomes 1). If the next boot still finds
  `is_first_boot != 0`, rboot falls back to `previous_rom`.
- A slot whose image fails `check_image()` is skipped; rboot tries the other
  slots in turn.
- ROM functions (from `rboot_rom.ld`): `SPIRead 0x40004b1c`, `SPIWrite
  0x40004a4c`, `SPIEraseSector 0x40004a00`, `ets_printf 0x400024cc`,
  `ets_delay_us 0x40002ecc`, `ets_memcpy 0x400018b4`, `ets_memset 0x400018a4`,
  `uart_div_modify 0x400039d8`.

### ESPHome / eboot side

- ESPHome's ESP8266 `firmware.bin` is one image: eboot at `0x0`, the app at
  `0x1000` (image header, segments, XOR checksum, length and CRC words at
  `0x1010`/`0x1014`). The Arduino updater copies a whole uploaded image to
  flash address `0x0`, so every normal ESPHome OTA also rewrites sector 0.
- eboot (BSD, in the Arduino core under `bootloaders/eboot`) takes its copy
  command from RTC memory, so an interrupted copy cannot be resumed.
- Measured ESP8266 image sizes (board `esp01_1m`): Wi-Fi + OTA 298,240 bytes;
  + plain API 309,088; + encrypted API 351,312; API + logger + fallback AP +
  captive portal 415,136; our plug build 413,712.
- In ESPHome's 1 MB map the app and the staging area for its next OTA share
  about 1,019,904 bytes, so ESPHome images should stay below roughly 500 KB.

### Toolchain

ESPHome's container already has everything for a freestanding ESP8266 build:
`xtensa-lx106-elf-gcc` 10.3.0 and the Arduino core 3.20704.0 with the NonOS SDK
headers (`spi_flash.h` etc.). No new downloads needed.

### Rehearsal rig

A spare D1 mini (ESP8266EX, 26 MHz crystal, 4 MB flash, CH340 on the server's
by-path, not by `ttyUSBn`) running Shelly's official SHSW-25 v1.14.0 factory layout, written
with `esptool` (`erase-flash`, then the parts above, DIO / 40 MHz / 2 MB). It
boots the stock firmware (rBoot v1.2.1-cesanta1, Mongoose OS 2.20.0, SDK
3.0.6), joins Wi-Fi and answers as `SHSW-25`. Files: `~/rehearsal/shelly25-stock/`.
The bench is found by its physical USB port (`scripts/rig_port.sh`), never by `ttyUSBn` (the numbers swap after a restart); the Zigbee coordinator's port is refused, and every destructive script also checks the chip's MAC.

## Design (as built)

### Package

A stock-style OTA zip. Take the official package for the model (read from a local
file, never redistributed), keep `manifest.json`, `boot`, `boot_cfg`, `rf_cal_data`,
`sys_params` and the app name, replace the `fw` part with the slot image and update
its size and checksums. Give it a version the stock updater has not seen (it ignores
a package with the running version). `tools/mkslot.py`, `tools/mkpackage.py`.

### Slot image and stub

`stub image | padding to 0x4000 | "SHFEBLOB" header (version, flags, size, SHA-256) | payload`.
The stub is a plain `0xE9` ESP8266 image (IRAM code, DRAM data, XOR checksum) that
runs entirely from RAM with ROM functions only (no Mongoose, no SDK start-up), so it
does not care which slot it lands in. `stub/core.c` holds the portable logic behind
a small flash-access interface (tested on the host with a simulated NOR flash);
`stub/stub.c` binds it to the ROM functions (`SPIRead`, `SPIEraseSector`, `SPIWrite`,
`ets_printf`).

### Boot sequence (forward path, measured)

1. The stock updater writes the package into the idle slot and flips the boot
   config (`is_first_boot = 1`). Stock resets.
2. rboot starts the stub. One boot does everything:
   - SHA-256 over the payload in place (about 0.6 s for 375 KB).
   - If the payload sits in the area the install overwrites (package landed in
     slot 0), stage a verified copy in the other slot first (about 5 s).
   - Install: body sectors from `0x2000` up with a read-back after each, then the
     boot-config sector (`0x1000`), then sector 0 (eboot) last (about 4.6 s).
3. The stub shrinks the hardware watchdog's timing registers and stops feeding it;
   the chip resets about 0.6 s later. eboot starts the ESPHome app at `0x1000`.

Total from the `/ota` trigger to ESPHome logging on its serial port: about 20 s
(slot 1 landing; the staging case adds about 5 s). Before the fast reset the stub
waited 28 s for the watchdog.

Why one boot: an earlier design relocated the whole slot image to slot 1 and reset.
After a watchdog reset the watchdog stays disarmed, so the second boot, which has to
end in another watchdog reset, hung.

### Payload kinds

- **Plain**: an ESPHome `firmware.bin`, installed at flash 0.
- **Segmented** (`FLAG_SEGMENTED`): a table sector (count, staging address,
  {dest, len} per segment) followed by sector-aligned segments written to arbitrary
  flash addresses. Used for the restore image.

### Reverse path (ESPHome to stock)

`tools/mkrestore.py` builds one file that the user uploads with a normal ESPHome OTA
(`esphome upload ... --file restore-stock.bin`):

`eboot sector (from an ESPHome firmware.bin) | stub at 0x1000 | blob at 0x5000 | segmented payload`

ESPHome's updater stages it (gzip), eboot copies it to flash 0 and loads the stub
from `0x1000`. The stub finds no rboot config (sector 1 is its own image header), so
it runs "standalone": blob at `0x1000 + 0x4000`, staging address from the table
(`0x100000`, above every destination), then it writes the stock bootloader (flash
parameters patched), a blank boot config (rboot writes its defaults on first boot),
the stock firmware to slot 0 and the factory filesystem to slot 0's filesystem area.
Stock then boots in its first-run state (Wi-Fi setup access point); the old Wi-Fi
settings are not kept.

### Recoverability (reasoning from the rboot source, not yet tested)

| Power cut during                           | Outcome on the next boot                                                     |
| ------------------------------------------ | ---------------------------------------------------------------------------- |
| stock updater writing                       | stock firmware still runs, old slot untouched                                |
| stub verifying (read-only)                  | stub reruns; if it crashes twice, rboot falls back to the previous slot      |
| relocation copy slot 0 → slot 1            | config still points at slot 0, rboot reruns the slot 0 stub                  |
| scratch saves / body move                  | sector 0 and config untouched, rboot boots the stub in slot 1, rerun         |
| boot-config sector written, sector 0 not   | rboot sees an invalid config, rewrites defaults, finds slot 0 bad, boots slot 1 stub, rerun |
| **erase / write of sector 0**              | **unrecoverable without a cable** (inherent: every ESPHome OTA has it too)  |
| after sector 0                              | eboot + ESPHome boot                                                         |

## Results (rig, 2026-12-06 and 2026-12-07)

### Spike 1: the stock updater takes our package

A hello-world stub (896 bytes) plus a 1 KB payload, packaged as a stock-style zip and
delivered with `/ota?url=`:

- The stock updater accepts a package whose `fw` part is our slot image and writes
  it byte-identical to the idle slot, recording its size in the boot config.
- `roms_sizes[0] = 0xB2FF0`: the firmware-size limit is **733,168 bytes**.
- rboot validates and starts our image from either slot (`current=1 previous=0
  first_boot=1 attempts=1 fw_updated=1` at that point).
- The stub runs from RAM: stack at `0x3ffffff0`, `ets_printf`, `SPIRead`,
  `SPIEraseSector`, `SPIWrite` work.
- After a stock-initiated reset the APB clock is 80 MHz and rboot's own messages come
  out garbled, so the stub sets the UART divider itself (`uart_div_modify`).
- A hung stub recovers by itself: the watchdog resets it, rboot sees an unconfirmed
  first boot and falls back to the stock firmware.

### Forward path

- A real Shelly 2.5 config (ADE7953, relays, inputs, logger, API, web server, fallback
  AP; 460,832 byte payload, 477 KB slot image) converts and boots through the slot 0
  staging path. It restores to stock through its own OTA.
- Package landing in slot 1: install in place. Landing in slot 0 (stock first moved
  to slot 1 with a repack of the official package): stage in slot 1, install. Both end
  in ESPHome answering on its API port in one OTA.
- A deliberately flipped payload byte gives `ERR_HASH` and nothing is erased or
  written (host test). On the rig: the stub reports the mismatch after 0.6 s of
  verifying and stops feeding the watchdog; 28 s later rboot falls back to the stock
  slot, which boots and answers on the network again.

### Reverse path

- ESPHome's OTA stages an upload in the top of the flash below 1 MB
  (`start=0x90000` for a 437 KB upload). That overlaps the stock firmware's slot 0
  filesystem (`0xBB000..0xFB000`). **A restore image holding only bootloader and
  firmware leaves stock unable to mount its filesystem** (`SPIFFS mount failed`,
  `FS init failed`, restart loop). Writing the factory `fs.bin` back fixed it, so the
  restore image carries the filesystem too.
- Shelly's `rboot.bin` has blank flash parameters in its header (`0xFF 0xF0`). If
  written as is, the stock SDK takes the flash for a 512 KB part and saves its system
  parameters at `0x7C000..0x7FFFF`, inside the firmware, which then crashes in a reset
  loop. A flasher normally patches the header; `mkrestore.py` sets DIO, 2 MB, 40 MHz.
- With both fixed: ESPHome OTA of the 934 KB restore image (527 KB gzipped, upload
  about 8.5 s) leads to stock booting, mounting its filesystem and running. Stub:
  verify 1.2 s, stage 12 s, install 12 s, then the reset. Flash afterwards equals the official parts (stock only rewrote its
  filesystem and rboot its config).

### Restore without the stub (tested 2026-12-07, one run)

The first restore attempt failed only because the filesystem was missing. A plain flash
image of 1,028,096 bytes, `[0, 0xFB000)`, holding the stock bootloader (flash parameters
patched), a blank boot-config sector, the stock firmware at `0x8000`, `0xFF` gaps and the
factory filesystem at `0xBB000`, uploaded as an ordinary ESPHome OTA (gzipped to 522,079
bytes), also restores stock: eboot copies it, loads the blank sector at `0x1000`, hangs,
the watchdog resets after 8 s and rboot starts stock. The flash afterwards equals the
stub-based restore (firmware identical, filesystem identical apart from one byte of
stock's own runtime config). So the stub is not required for the restore.

What the stub adds: a SHA-256 check, a staged copy that survives the install, read-back
of every sector, and no dependence on eboot's in-place inflate. That inflate is the
weak point of the plain image: the gzipped upload is staged just below `0xFB000` and the
last sectors of the output are written over the end of it. It worked here, so eboot must
read ahead, but the margin has not been measured (I did not read eboot's source for it),
and a larger gzip size could break it. Not yet tried: a second run, other app sizes.

### What the stock updater needs from the package (tested 2026-12-07, SHSW-25 only)

The official zip is not needed for the forward path. A hand-built zip with a hand-written
manifest was tried against the rig:

| Package | Result |
| --- | --- |
| manifest with only the `fw` part | rejected (the Shelly drops the connection after the manifest) |
| `fw` + `fs` parts, real app name `switch25`, no boot / boot_cfg / rf_cal / sys_params parts | accepted, converted |
| same, with a blank (all `0xFF`) 256 KiB `fs` part | accepted, converted |
| `fw` + official `fs`, made-up app name | rejected |

So the updater needs: the right app name for the model, an `fs` part (content irrelevant,
blank works), our `fw` part, matching checksums, and a version it has not seen. The `fw`
part's `addr`/`addr1`/`src` fields were copied from the official manifest and not varied.
Per model we need only a small table (app name, boot-config address, limits), no Shelly
blobs. The restore path does need Shelly's stock firmware, factory filesystem and
bootloader, so those are fetched from Shelly at restore time (or taken from a local zip).
A second round of greedy elimination (`scripts/manifest_probe.py`, each trial built from
the previous accepted manifest minus one thing; a rejected package leaves the board
untouched) found the smallest accepted manifest on the 2.5:

```json
{"name": "switch25", "version": "<unseen>", "platform": "esp8266",
 "parts": {"fw": {"src": "switch25.bin", "size": N, "cs_sha1": "..."},
           "fs": {"src": "fs.bin", "size": 16, "cs_sha1": "..."}}}
```

| Dropped | Result |
| --- | --- |
| `build_id`, `build_timestamp` | accepted |
| `cs_sha256` (both parts), `addr`/`addr1` (both parts), `type`/`fs_size` of the `fs` part | accepted |
| `fs` part of 256 B and of 16 B (blank) | accepted |
| `platform` | **rejected** |
| `cs_sha1` of the `fw` part, or of the `fs` part | **rejected** |
| `fs` part of 0 bytes | **rejected** |

So `name`, `version`, `platform`, and for both parts `src`, `size` and `cs_sha1` are
required; everything else is optional. The file layout in the zip (folder
`<name>-<version>/`, manifest first, stored) was not varied. Untested: other models, a
differently named folder, `fs` content other than blank.

### A real pristine Shelly 2.5 (2026-12-07)

A factory-fresh unit (never configured, firmware build `20190807-153757/???`, in its own access-point mode) was
read out over serial (ESP8266EX, 2 MB Winbond flash; one clean full read, kept privately). What it shows:
- Bootloader banner `rBoot v1.2.1 - richardaburton@gmail.com` with `Big flash` (the old string, not `-cesanta1`), but
  the boot config at `0x1000` is in the **same layout** the stub parses: slot addresses at byte 12
  (`0x8000`, `0x108000`), `roms_sizes` `0xB2FF0`, filesystems `0xBB000` / `0x1BB000` of `0x40000`, with
  `previous_rom` / `is_first_boot` / `boot_attempts` / `fw_updated` fields. Slot 1 and the second filesystem are erased.
- So the stub's config check accepts it; no second config format is needed. (An earlier bench test with the config in
  the original rBoot layout, slot addresses at byte 8, made the old bootloader report "Rom 1 is bad".)
- On the bench, the same old bootloader printed `First boot, attempt 0` / `Boot is unconfirmed`: it has the
  first-boot fallback.
- What is still unknown: what the 2019 firmware's own updater does with our minimal package, and whether the stub
  installs when started by this bootloader after a stock-initiated reset. A hand-built bench test (hardware reset, no
  stock updater) stalled after about 35 sectors; it has no control run with the new bootloader and is not conclusive.

### The real Shelly 2.5, end to end (2026-12-07)

The pristine unit (firmware 20190807-153757/???, old bootloader) was converted and adopted. What worked and what did not:
- **Our site's package was rejected** by the 2019 updater. It sends no User-Agent and no Range header, only
  `X-MGOS-FW-Version: esp8266 1.0 20190807-153757/???`. With the minimal manifest it downloaded for about 4 s, then
  restarted and came back as stock (the zip had only been read as far as the first part; a 256 KiB filesystem part
  made no difference). With a manifest in the layout of Shelly's own 1.5.6 package (fw part replaced, other parts
  and files as shipped) it accepted the package. The smallest manifest the 2019 updater takes is not yet known.
- Under the old bootloader the stub ran as designed after the stock-initiated reset: found the config at `0x1000`,
  verified the payload, installed in about 3 s, reset through the watchdog (`rst cause:4`), and eboot started ESPHome.
  The earlier bench stall was an artifact of the hardware-reset test setup.
- ESPHome came up on `192.168.4.1` with the captive portal; entering the home Wi-Fi there worked first time; the node
  advertised `shelly-<mac>` with the model's import URL (`models/SHSW-25.yaml@main`) and the dashboard offered it.
  Adopting it wrote a config that includes the YAML from GitHub; the dashboard compiled it (439 KB), uploaded it over
  the air (315,840 bytes gzipped), and the unit rebooted into the full configuration: two relays, two inputs, the
  ADE7953 power meters, temperature, API with encryption, OTA.
- Images kept privately: the pristine factory image, the converted unit's flash, and the pristine firmware with the
  Wi-Fi filesystem from the conversion run (the old unit as it was, for replaying on the bench).
- The 2019 firmware sends no User-Agent, so the app name cannot be read from the request for such units.

### A second real Shelly 2.5, on mains (2026-12-07)

The owner's other SHSW-25, wired to mains: 2019 factory firmware (`20190807-153757`), no login, both relays off at 0 W,
up for 12 hours, a stock update offered. Read-only requests first; I changed nothing on it until the owner had converted it.
- **Conversion from the live site** (by the owner): a read-only watch saw the stock firmware answer with update status
  `pending`, then stop answering at 19:53:15. ESPHome (the bootstrap) answered on port 6053 at the same address at 19:55:06
  (1 min 51 s later) after the owner entered the Wi-Fi in the *Shelly Setup* portal.
- **Adoption:** a config including `models/SHSW-25.yaml@main` (Wi-Fi and API key from `secrets.yaml`, so the YAML holds no
  secrets) was compiled and uploaded with `esphome run --device`: 439,248 bytes, 315,839 gzipped, 4 s upload, OTA successful.
  The unit then ran the full configuration with the encrypted API and its 10 entities.
- **Readings:** voltage 236.9 V (the chip measures real mains), temperature 56 C, currents and powers about zero (within
  0.3 W), both inputs off.
- **Relays:** switched through the API, each relay on for 3 s, twice (8 switchings): the state reports followed every command and
  the owner heard the clicks.
- **Not covered that day:** a real load. With nothing connected the power readings could not show whether `Power 1` is relay 1.
  The ESPHome device database's Shelly 2.5 page says the two ADE7953 channels are swapped (relay 1 is measured by channel B,
  relay 2 by channel A) and that channel B's power is inverted. `models/SHSW-25.yaml` then mapped `_a` to "1" and `_b` to "2"
  with no sign correction.
- **Settled on 2026-12-08 with a shutter motor** (see "A Shelly 2.5 as a shutter motor controller" below): the database was
  right. Relay 1 (GPIO4) is measured by channel B and relay 2 (GPIO15) by channel A. Relay 1 on gave 0.53 A and about -120 W
  on channel B; relay 2 on gave 0.53 A and about +120 W on channel A. `models/SHSW-25.yaml` now names the channels the other
  way round and multiplies channel B's power by -1. Adopted units pick this up the next time their config is compiled (the
  dashboard refreshes a git package after a day); the entity names do not change, only which relay each one follows.

### A Shelly 2.5 as a shutter motor controller (2026-12-08)

The owner's desk unit (`shelly-f33607`) went into a wall box to drive a roller shutter. It runs a config of its own, not the
adoption package, using ESPHome's `current_based` cover (https://esphome.io/components/cover/current_based/), because the cover
needs ids on the relays and the current sensors. What the real motor showed:
- **Wiring and channels:** the motor drew 0.52 A (about 120 W) in both directions and idles at 0.018 A on the meter. The
  motor's own limit switch ends each run by cutting the current, which the cover sees. Which relay was "up" depended on how the
  motor was wired, so it is decided in the config; the channel mapping is the one in the section above.
- **Interlock:** ESPHome's `interlock` only waits when it has to switch the other relay off itself. After a stop both relays are
  already off, so a start could follow within milliseconds. The cover's open and close actions therefore switch the other relay
  off and wait 300 ms before switching their own on. The relays are off at boot.
- **Position:** the shutter does not move the whole time the motor runs. At the bottom the motor runs 7-8 s more to close the
  slats, and going up from closed it runs about 8 s opening them before anything moves. One straight-line travel time left
  a 50% move about 10% out in both directions. The durations are now the visible travel (20.2 s down, 21.7 s up, from partial moves judged by
  eye, each about 10% uncertain); a full close still ends on the current drop, and a small script holds the position estimate at
  0% for the 8.4 s delay when going up from closed. A 50% move then stopped at half the window in both directions.
- **Obstacle detection:** the cover's obstacle check has no start-up delay, so keep the threshold well above the running current
  (0.62 A here). Setting it below the running current for one flash showed that a detection stops the motor within 0.6 s. The
  rollback after a detection never worked: the sensor updates every 0.5 s, so 0.3 s after the stop the old current is still read
  in the opposite circuit and the cover cancels the rollback as a welded relay. `obstacle_rollback: 0%` gives a clean stop.
  The sensitivity against a real obstacle was not tested.
- **A stray stop:** one move after a flash stopped early (about 2 s, no log line). The owner had touched the wall rocker by
  accident at about that time, and releasing it calls `cover.stop`, so that is the likely cause; the event was not logged
  then. Eight later moves, including the first after a reboot, all stopped on target. Wall-switch events are now logged.

### A real Shelly 1 on stock 1.6.2 (2026-12-07)

A second-hand Shelly 1 (`SHSW-1`, hostname `shelly1-E0E9A4`, hardware `prod-2018-08` batch 2), found by a full flash backup
over serial (read-only, 53 s at 460800 baud; kept privately): old `rBoot v1.2.1`, boot config at `0x1000` pointing at slot 1,
stock **1.1.3** in slot 0 and **1.6.2** in slot 1, a Wi-Fi network of its previous owner stored, no login in the settings.
Wired with Shelly's own pinout of the Shelly 1 (flash/debug header, top to bottom: GND, GPIO0, 3.3V, RXD, TXD; RX and TX
crossed to the adapter; GPIO0 to GND at power-up for the flash mode; never together with mains). It was put on the owner's
Wi-Fi through its own access point, and its offered update to 1.14.0 was not taken: the point was to convert from 1.6.2.
- **Conversion from the live site** (by the owner), with the serial capture running: stock status `updating` at 20:49:50,
  offline at 20:49:59. The stub's own log: boot config found at `0x1000`; running from slot 0 (`0x8000`), because the
  unit ran from slot 1 and the stock updater wrote the other one; payload `0x5a070` bytes at `0xc030`, SHA-256 ok; staged
  at `0x108000` (slot 1, over the running 1.6.2) and verified; installed; reset through the watchdog (`rst cause:4`);
  ESPHome up. 8 s from the stub's first line to the reset. The bootstrap reached the LAN 62 s after the Shelly went
  offline, after the owner entered the Wi-Fi in the portal.
- **What it shows:** a real Shelly 1, build 1.6.2 (March 2020: between the 2019 build and 1.10, a range that could not
  be rigged on the bench), the old bootloader, and the landing in slot 0 with the stub's staging copy over the running slot.
- **Adoption** (by me, at the owner's request, with the file as published): `esphome run --device` compiled it and the OTA
  succeeded (306,490 bytes gzipped); the unit then reported exactly its two entities, `Relay` and `Input`, over the encrypted API.
  ESPHome's cached clone of this repository (refreshed once a day) did not know the new file ("models/SHSW-1.yaml does not
  exist in repository") until that one cache directory was removed; a dashboard that cloned the repository in the last day
  shows the same for a model added since, and it clears itself within a day.
- **Not covered:** the relay and the SW input in use (no mains with the adapter attached, so the relay coil has no supply).
- **Adoption packages:** until this unit only the SHSW-25 had a model file; every other package adopted `generic.yaml`, a node
  without relays or inputs. `models/SHSW-1.yaml` adds the Shelly 1's relay (GPIO4) and input (GPIO5), both from Shelly's pinout and
  the ESPHome device database; the site's Shelly 1 package carries it from now on. `test/test_models.py` checks every model file.

**Back to the bootstrap, ready to adopt again (same day).** The Shelly 1 was then put back on the hosted bootstrap: the payload of
the site's `SHSW-1.zip` (verified with `verify_package.py`, hash checked against the package header, adoption URL inside),
uploaded with a standalone stdlib OTA uploader (the ESPHome OTA protocol without ESPHome; kept outside the repository in
`~/gosund-flash/ota_upload.py`, tested against a local fake device and for real on this unit). Afterwards the unit, by then on mains
and no longer on the serial adapter, answered without an API key, with no entities and no encryption, advertising the
Shelly 1 adoption URL: the hosted bootstrap. It rejoined the Wi-Fi by itself although the bootstrap holds no Wi-Fi settings: the
chip keeps the network it was given earlier (through the portal) in its own flash, so a re-flashed bootstrap is adoptable without
the portal, and those settings only go away with a flash erase or a restore. The dashboard will not list a node whose name it already
has a config for, so `shelly-e0e9a4.yaml` (and its key in `secrets.yaml`) was removed; the Device Builder then listed `shelly-e0e9a4`
as importable with `models/SHSW-1.yaml`. (No serial log of that reboot: the adapter had been unplugged.)

A second second-hand unit, a Shelly 2.5 that "never came online", turned out healthy: its flash held working stock firmware
(1.9.4 / 1.13.0) and another network's Wi-Fi settings. Flashed over serial with ESPHome and the SHSW-25 model after a full backup,
it joined the owner's Wi-Fi 9 s after power-up, found the ADE7953 on I2C `0x38` and reports all 10 entities. Relays not
exercised (no mains). This route (serial) does not exercise our update path.

### Landing slot and the address fields (bench, 2026-12-07)

Every earlier minimal-package test started with the unit running from slot 0, so the package landed in slot 1. A unit
that was ever updated through Shelly's updater runs from slot 1, and the package must then land in slot 0. Bench board
replaying the real 2019 unit (old bootloader), stock 1.14.0, serial capture and boot-config readback for every trial:

| Unit runs from | Package lands in | no `addr` fields | fw `addr` only | fw `addr`+`addr1` | all four (fw and fs, `addr`+`addr1`) |
| --- | --- | --- | --- | --- | --- |
| slot 0 | slot 1 | converts | downloads, not installed | downloads, not installed | converts |
| slot 1 | slot 0 | rejected at once | downloads, not installed | downloads, not installed | converts |

Rule: give the `addr`/`addr1` of the fw part **and** of the fs part, or none; none works only when the package lands in
slot 1. Half-specified addresses leave the fs part without a target, so the updater either rejects the package
(Uni, Bulb Duo) or downloads it and stops before writing the boot config. `tools/mkpackage.py` now always writes all
four (from `tools/models.json`); `tools/verify_package.py` checks for them. With this manifest all nine verified models
converted again (regression run), and the 2.5 converts in both directions on the old bootloader.

Live check after the fix was deployed (bench, replay of the 2019 unit, Shelly's own update to 1.14, so running from slot 1
with the old bootloader): `http://<ip>/ota?url=http://shelly.frim.nl/SHSW-25.zip` converted it. The stub found the config at
`0x1000`, verified the payload, staged it at `0x108000` (it was running from slot 0 after the landing), installed and
reset through the watchdog.

Also measured on the bench, replaying the unit's own 2019 image:
- Shelly's own update from the 2019 firmware to 1.14.0 works (about 20 s) and **does not touch the bootloader**:
  sector 0 is byte-identical afterwards (`rBoot v1.2.1 - richardaburton@gmail.com`); the update writes 1.14.0 into slot 1,
  sets `roms_sizes[1]` and flips `current_rom` to 1.
- The 2019 firmware's updater needs more than the 1.14 one. Greedy elimination from the manifest layout of Shelly's own
  1.5.6 package (`scripts/legacy_probe.py`, bench replay of the real unit; the first run had a harness flaw that made some
  trials fetch nothing, fixed by waiting until the unit offers an update and retrying) found:
  - **required:** `platform`, `build_id` and `build_timestamp` (any text), and the `addr` of the fs part;
  - **not needed:** `cs_sha256`, the `boot`, `boot_cfg`, `rf_cal_data` and `sys_params` parts and their files, the fs part's
    block / erase / page size, `fs_size` and `type`, the fw part's `addr`, and a full-size filesystem (16 bytes is accepted).
  So one manifest serves both families: the 1.14 minimal manifest with all four addresses plus `build_id` and
  `build_timestamp` (newer firmware ignores those two). `tools/mkpackage.py` now writes exactly that. It converted the replayed
  2019 unit **directly**, without the update-first step (sector 0 afterwards: eboot, ESPHome app at `0x1000`), and still
  converts 1.14 in both landing directions on the bench.
- The 2019 firmware and its bootloader handle both slots: with the firmware and its filesystem copied to slot 1 and the boot
  config pointing there (`scripts/bench_2019_slot1.py`; the unit then answers as `20190807-153757/???` from slot 1), the same
  package lands in slot 0 and converts it (sector 0 afterwards: eboot, ESPHome app at `0x1000`). So the 2019 build converts
  from either slot with the one manifest. (`scripts/bench_try.py` can report "no request" for a run in which the unit did fetch
  and convert; verify by reading sector 0.)
- A hardware-reset (esptool) test of the stub under the old bootloader stalled mid-install; started the way a real
  update starts it (stock-initiated reset) it works. Treat the hardware-reset result as a test-setup artifact.

### Hardware watchdog

- Armed when the stub starts, in both flows (`0x60000900` reads `0x39`), but with
  different timing: about 28 s after a stock-caused reset, about 8 s after an ESPHome
  reboot (eboot). Writing `0x73` to `0x60000914` feeds it; the stub does that on every
  flash operation. Without it the standalone stub is reset in the middle of its
  staging pass; eboot then starts the stub again, which only worked because nothing
  had been overwritten yet.
- After a watchdog reset the watchdog stays disarmed: a stub that has already been
  reset once spins forever, and the restore never finishes. Hence the single boot.
- Writing `1` to `0x60000904` (reg1), `0x60000908` (op) and `0x6000090C` (op_nd) and
  then feeding once makes it bite within about 0.6 s, in both flows. Writing only
  `op = 0` did not shorten the wait. (The meaning of the registers is inferred from
  these experiments, not from documentation.)
- An RTC software reset by the stub left the chip unable to boot the new bootloader
  (hardware and watchdog resets worked), so the stub does not use it.

### Wi-Fi settings on the rig

A golden image of the rig's full 2 MB flash (stock plus the home Wi-Fi settings, so no
phone step is needed) lives outside the repository (`~/rehearsal/golden/`, contains
the password). `scripts/rig_restore.sh` rewrites it in about 25 s.

## Compatibility (rig, 2026-12-07)

### Which Gen1 models are in scope

`tools/models.json` is built (`tools/build_models.py`) from the 42 packages in Shelly's firmware
list (`https://api.shelly.cloud/files/firmware`, direct URLs like
`http://firmware.shelly.cloud/gen1/SHSW-25.zip`). It holds facts only: app name, chip, slot and
filesystem addresses, boot-config address.

| Group | Models | In scope |
| --- | --- | --- |
| ESP8266, rboot, Mongoose OS | 33, e.g. SHSW-1, SHSW-PM, SHSW-21, SHSW-25, SHSW-L, SHPLG-S, SHDM-1/2, SHRGBW2, SHIX3-1, SHUNI-1, SHBDUO-1, SHEM, sensors | yes |
| ESP32 Plugs (AU, IT, UK) | 3 | no, other chip |
| CC3200 (Plug, Smart Sensor, 4Pro) | 3 | no |
| Silicon Labs EFR32 (Motion, TRV) | 3 | no |

All 33 ESP8266 models use the same slot layout (`0x8000` / `0x108000`, filesystems `0xBB000` /
`0x1BB000`, 256 KiB) except Plug2 (4 MB: slots `0x100000` / `0x200000`, filesystems `0x8000` /
`0x300000`). The boot config is at `0x1000` on some and `0x7000` on others, so the stub looks at
both and takes the one that holds a sane rboot config. (rboot's built-in default for slot 1 is
`0x100000` on at least the Shelly 1; the stub reads the real config, so it does not care.)

### Forward path per model (minimal package, stock v1.14.0, rig laid out from the model's package)

| Model | App | Boot config | Result |
| --- | --- | --- | --- |
| SHSW-25 (2.5) | switch25 | 0x1000 | converted |
| SHSW-1 (1) | switch1 | 0x1000 | converted |
| SHSW-PM (1PM) | switch1pm | 0x1000 | converted |
| SHPLG-S (Plug S) | shelly-plug-s | 0x7000 | converted |
| SHRGBW2 | rgbw2 | 0x7000 | converted |
| SHIX3-1 (i3) | ix3 | 0x1000 | converted |
| SHUNI-1 (Uni) | uni | 0x1000 | converted |
| SHBDUO-1 (Bulb Duo) | bulbduo | 0x7000 | converted |
| SHPLG2-1 (Plug2, 4 MB layout) | shelly-plug2 | 0x7000 | converted |
| SHSW-21 (2), SHSW-L (1L), SHDM-2 (Dimmer 2), SHEM | | | not testable: their firmware restarts in a loop on the bare board (missing hardware), also with its own factory filesystem |

In every converted case the updater's User-Agent started with the app name from the table, and the
stub ran and installed. The untestable four share the layout and the updater build with the tested
ones; they are not proven.

Rules found for the manifest (beyond the 2.5 findings above):
- The zip lists the files in the order of the manifest's parts (manifest, `fw`, `fs`); Uni and Bulb Duo reject
  the other order. The address fields: see "Landing slot and the address fields" below (all four, always).
- `scripts/manifest_probe.py MODEL` reruns the elimination for any model.

Restore path per model: `mkrestore.py` now takes the boot-config address from the model's package.
Verified on the rig for SHSW-1 (config at `0x1000`) and SHPLG-S (`0x7000`): ESPHome OTA of the
restore image, stock of that model boots and mounts its factory filesystem. Not supported: models with
a non-standard layout (Plug2), because the stub's staging limit assumes a 2 MB flash.

### Older stock firmware (SHSW-25, rig laid out like a factory unit of that version)

| Version | Result |
| --- | --- |
| 1.10.0, 1.10.4, 1.11.8, 1.12.1, 1.13.0 (and 1.14.0) | converted with the same minimal package |
| 1.5.6, 1.6.0, 1.8.0, 1.9.0, 1.9.4 | cannot be rigged: these firmwares print `MISSING HWINFO` and restart. They want the factory-written `hwinfo_struct.json` in the filesystem, which the rig does not have (also not after a downgrade through the stock updater, which migrates the filesystem). Real devices have it, so this is a rig limit, not a result. |

1.5.6 and 1.6.0 also ship an older bootloader (`rBoot v1.2.1`, not the Cesanta fork, no second slot
address in the manifest); from 1.8.0 on the bootloader is the one we test with. Devices that old
should be updated to current stock first (an ordinary stock update), then converted. Shelly's packages up to 1.7.0
carry `rBoot v1.2.1` (plain, one slot, no second-slot address); from 1.8.0 on it is the Cesanta fork with two slots.
No package says how an update crosses that gap (`boot` is never marked for update), so a unit that shipped before 1.8
may still have the old bootloader after updating, and with it a different boot-config layout than the stub expects.
The stub would then stop before writing (invalid config), but the old bootloader may have no fallback to the stock
slot. Seen in the wild: a Shelly 2.5 reporting firmware build 20190807-153757 on 2026-12-07. Not tested: this needs a
flash backup of such a unit to rig the bench with.
The official packages all say `version: 1.0`, which the updater treats as already installed;
downgrading through the stock updater needs a repacked zip with another version string.

### What the stock updater sends and accepts

Request: `GET <url>` with
`User-Agent: switch25/1.0 (MongooseOS/202301031927; esp8266)`,
`X-MGOS-Device-ID: shellyswitch25-XXXXXX AABBCCXXXXXX`,
`X-MGOS-FW-Version: esp8266 1.0 20230913-112234/v1.14.0-gcb84623`, `Range: bytes=0-`,
`Connection: close`. The first token of the User-Agent is exactly the app name the manifest needs,
so a server can answer every model from one URL. (It is not the model code: `SHSW-25` is not in
the request; the hostname in the device id has the form `shelly<kind>-<suffix>`.)

Client behaviour (probes with a harmless corrupted package, `scripts/client_probe.py`):
- plain HTTP/1.1 with `Content-Length`: works; HTTP/1.0 response: works (a `200` to the `Range`
  request is fine)
- `302` redirect to another http URL: followed
- chunked transfer encoding (no `Content-Length`): the Shelly resets the connection
- `https://` URL: the Shelly does not even open a connection (tested with a self-signed server)

A `206 Partial Content` answer with `Content-Range` to the Shelly's `Range: bytes=0-` is fine too
(tested; nginx, S3, GCS, GitHub Pages and Surge all answer that way), and so is a bare host as URL.

So a hosted package must be served over plain HTTP, with `Content-Length`. Hosts that force HTTPS
(`*.pages.dev` is reported to redirect, GitHub Pages does) cannot be used directly; a custom domain
with HTTP allowed could. Not verified against Cloudflare itself.

### Where plain HTTP is possible (probed 2026-12-07 with HEAD requests to existing public sites)

| Host | Plain HTTP | Notes |
| --- | --- | --- |
| Cloudflare Pages / Workers default domains | 301 to HTTPS | not usable |
| Netlify, Vercel, Firebase Hosting, Neocities, GitLab Pages | 301/308/302 to HTTPS | not usable |
| jsDelivr, unpkg, statically.io | 301 to HTTPS | not usable |
| GitHub Pages (`github.io`) | **not for a fresh repo**: a new site answers 301 to HTTPS (`https_enforced: true` from the start) and the API refuses to turn it off (`The certificate does not exist yet`, still after 10 minutes, although HTTPS works through the shared certificate). An old pre-2016 site did answer 200 over HTTP. A custom domain works (see below) | tried 2026-12-07 with a throwaway repo |
| Surge.sh | served: existing sites answer 200 over HTTP, with `Content-Length`, 206 for ranges | free, no card; small operator |
| Google Cloud Storage (`http://storage.googleapis.com/<bucket>/<file>`) | served, `Content-Length`, 206 for ranges | free tier is enough, but needs a billing account |
| SourceForge file releases | 302 to an `http://` mirror | long redirect URL, mirrors vary; untried with a Shelly |

End-to-end over the real Internet (2026-12-07): a SHSW-25 on the rig was told
`http://<ip>/ota?url=http://shelly.frim.nl/switch25.zip`; it fetched the 385,892-byte generic bootstrap
package from GitHub Pages over plain HTTP, the stub verified and installed it, and ESPHome came up in its
Wi-Fi setup mode (`Shelly Setup` access point, captive portal). The published package was checked against
the ESPHome secrets file beforehand (none of the values in it). Static hosting means one URL per model; the
Shelly's `/shelly` reply cannot be read from a web page (no CORS headers), so the landing page has to ask
for the model.

### Publishing (live since 2026-12-07)

The repository `pieter/shelly-gen1-esphome` builds and publishes everything. `.github/workflows/site.yml` (on every push
to `main`, about 1.5 minutes): host tests, compile the bootstrap firmware (ESPHome pinned in the workflow, which also
fetches the ESP8266 compiler), build the stub, then `tools/build_site.py` makes one package per publishable model
(26 of the 33 ESP8266 models: the 7 battery devices are left out), verifies each with `tools/verify_package.py`, writes
`packages.json`, `SHA256SUMS` and the landing page, and deploys `dist/` to GitHub Pages with the custom domain
`shelly.frim.nl` (Enforce HTTPS off). Each package differs only in the model's app name, the `addr` fields for the 4 MB
layout, and the `dashboard_import` URL patched into the bootstrap (the model's YAML in `models/` if there is one, else
`models/generic.yaml`). Only the Shelly 2.5 has its own model YAML so far; pin maps for the others must come from a source
that can be checked, not from memory.

Checked after the first deployment: all 26 packages download over plain HTTP with matching checksums and verify;
`http://shelly.frim.nl/SHSW-25.zip` and `.../SHPLG2-1.zip` (4 MB layout) converted the rig through the stock updater
exactly as the landing page's link does; two of the CI-built packages (2.5 and Plug S, boot config at `0x7000`) were
also run from the local build before publishing.

### Bootstrap firmware and adoption

`bootstrap/shelly-gen1-bootstrap.yaml` is a generic first-boot ESPHome firmware (364 KB): no Wi-Fi
settings, an access point `Shelly Setup` with captive portal, `api`, `ota` and
`dashboard_import` (needs `esphome.project`; `name_add_mac_suffix` keeps several apart).
- Converted on the rig through the stock updater: boots, starts the AP and captive portal.
  Entering Wi-Fi in the portal was not tested (no way to join the AP from the server).
- A variant with Wi-Fi baked in: after conversion the device advertises
  `shelly-<mac>._esphomelib._tcp` with `package_import_url`, `project_name` and `project_version`
  in its mDNS record, and ESPHome's dashboard on the server listed it under *importable* with that
  URL. Adopting (the dashboard fetching the model's YAML from the URL) was not run; the URL in the
  test was a placeholder.
- The import URL can be chosen per request: it is a NUL-terminated string in the firmware, so a
  server (or CI) can patch it in the prebuilt binary (`tools/patch_import_url.py`, shorter or equal
  length, NUL padded) before hashing it into the slot image. Tested on the rig: the patched
  firmware boots and advertises the new URL over mDNS; nothing in the boot path checks a checksum
  of the app. The URL has to be of the `github://owner/repo/path.yaml@ref` form, because the
  dashboard fetches it from GitHub, so the per-model YAML files live in a repository.
- ESPHome's own `esphome upload`/`run` cannot push to a stock Shelly (its upload code knows only
  the `esphome` and `web_server` OTA platforms), so the package still has to be fetched by the
  Shelly from a server.

## Test plan and status

1. Spike on the rig: done.
2. Host simulator: the stub core runs on x86 against a simulated flash
   (`test/run_host_tests.sh`; installs, staging, tamper, dry run, bad config, restore
   path, bad tables), with sanitizers. Power-cut injection: **not done by choice**.
3. Rig, dry run: done (forward, flag in the blob). Restore dry run only on the host.
4. Rig, full install of a minimal ESPHome bootstrap (375 KB): done, both slots.
5. Rig, fault injection: skipped by choice.
6. Reverse path through an ordinary ESPHome OTA: done.
7. A real Shelly 2.5, with a full flash backup over serial first: done (2026-12-07). Converted from the 2019 factory
   firmware (our site's first package was rejected by its updater; fixed with the unified manifest), adopted, then the
   loop ran over the air: ESPHome to the 2019 firmware (restore image through ESPHome OTA), the 2019 firmware to 1.14 by
   Shelly's own update, 1.14 back to the 2019 firmware (private package, Wi-Fi kept), and the 2019 firmware straight to
   ESPHome from `http://shelly.frim.nl/SHSW-25.zip`, then the captive-portal Wi-Fi step. The unit was on a desk, powered
   from a USB power bank: no mains load, not in a wall.
8. A second real Shelly 2.5, on mains: done (2026-12-07), see "A second real Shelly 2.5, on mains". Converted and adopted;
   the relays switch; no load was connected.

## Open questions

- Differences between the D1 mini (4 MB flash, other flash chip, USB power) and a real
  Shelly, including its actual rboot header and sector contents (take a full
  flash backup first).
- Cold-boot case: if the watchdog were not armed when the stub starts, nothing would
  reset the chip after the install. Not observed in either flow.
- Whether the ESPHome OTA paths other than `esphome upload` (dashboard, web server
  `/update`) accept the 934 KB restore image; the uncompressed size is above the free
  sketch space, so it relies on the gzip upload.
- Restore size limit: the gzipped restore image (about 516 KiB) must fit beside the
  running ESPHome app below `0xFB000`. A 457 KB Shelly 2.5 build (ADE7953, relays,
  inputs, web server) restores fine; apps above roughly 490 KB need a smaller ESPHome
  firmware first. `mkrestore.py` warns about it.
- Keeping the stock Wi-Fi settings across the restore (the stub could carry them
  over from a backup the user makes before converting).
- Other Gen1 models: boot-config address `0x7000` instead of `0x1000` (Dimmer 2,
  Plug S, Bulb, RGBW2 and others), app names, slot addresses, flash size.
- Larger ESPHome payloads: forward limit is 733,168 bytes of slot image minus the
  stub; the staging copy must fit in the other slot.
- **ESPHome 2027.3.0 removes the plaintext OTA fallback**: investigated, with a tested fix that is not shipped yet. See
  "ESPHome OTA encryption and the adoption step".
- Shelly 2.5 power channels in `models/SHSW-25.yaml`: swapped and one inverted according to the ESPHome device database,
  unverified here (no load has been connected to a converted unit); see the mains section above.

## The `shelly-esphome` command (2026-12-07)

`shelly_gen1_esphome/` (`pyproject.toml`, standard library only) builds the package from any ESPHome ESP8266
`firmware.bin` or compiled YAML and can serve it to a Shelly and trigger the stock updater. Inputs: `--bin` or `--yaml`;
stub: published (`https://shelly.frim.nl/stub.bin`, checked against `stub_sha256` in `packages.json`), `--stub FILE`
or `--build-stub` (the ESP8266 compiler and esptool that ESPHome keeps in its cache; same flags as `scripts/build_stub.sh`);
output: `--zip`, `--flash IP`, or both. The model comes from `--model` or from `/shelly` on the device, and `--model` must
match the device. Outcomes of `--flash`: ESPHome answers on port 6053 (exit 0); the device took the package and left the
network without ESPHome appearing (3, normal for a firmware without Wi-Fi settings); it never fetched the package (4);
it still answers as stock 90 s after the download (5).

Tested on the bench (D1 mini laid out as the model, stock 1.14.0):
- In the ESPHome container, one command: `--yaml` (a user config including `models/SHSW-25.yaml` from GitHub, 396 KB
  firmware) with `--build-stub` and `--flash`: compiled, built the stub, converted the board; the device then ran that
  config under its own name with all ten entities. No bootstrap, captive portal or adoption step was involved.
- On the host, without the container: `--bin` of that firmware with `--flash` and the model read from the device, for
  SHSW-25, SHSW-1, SHPLG-S (boot config at `0x7000`) and SHPLG2-1 (4 MB layout): all converted. A wrong `--model` is refused.
- The wheel (built with `uv build`) contains the tools and stub sources; `uvx --from <wheel>` ran from another directory and
  wrote a package that `verify_package.py` accepts. Unit tests (fake Shelly, 31 cases with the restore ones) pass on the host and in the container.
- Not tested: a real Shelly through this command (the web flow was, see above), a Shelly with a login set (`--auth` is
  covered only against the fake), and the 17 models without a bench.

`--restore` (same command): `tools/mkrestore.py` is now a library (`segments_from_official`, `segments_from_image`,
`build_image`, `upload_room`) with the old command line on top; four images made before and after the refactor (official
SHSW-25 and SHPLG-S, dry run, from a backup) are byte-identical. The command takes the stock parts from Shelly's package
(downloaded from `http://firmware.shelly.cloud/gen1/<MODEL>.zip`, which answers on plain HTTP only, or `--stock-zip`) or
a full backup (`--stock-image`), the boot loader and the size of the running app from the ESPHome firmware (`--yaml`,
compiled, or `--bin`), and uploads with `esphome upload --file` (so `--flash` needs the device's config for its OTA
settings). It refuses `--flash` when the gzipped image would not fit below `0xFB000` beside the running app.
Tested on the bench (container, SHSW-25, stock 1.14.0 converted to ESPHome by the command first):
- Official package downloaded by the command: the upload (527,741 bytes gzipped) was accepted; the serial log shows the stub
  standalone, payload SHA-256 ok, staged copy verified, installed, reset through the watchdog, then stock Mongoose OS
  1.14 mounting its factory filesystem (SPIFFS, 83 KB used) and restarting once. The Wi-Fi settings are gone, as designed.
- `--stock-image` with the rig's golden backup: after the upload stock answered on `/shelly` at the same address, with the
  Wi-Fi settings back, and the command reported it (exit 0).
- A real bug found on the way: with a cached build (`ninja: no work to do`) the command could not find `firmware.bin`,
  because the device name was read from the model package's nested `project: name:`. Fixed (only the first-level `name:` of
  `esphome:` counts) and covered by a test with a nested project name and an older firmware of another device beside it.
- Not tested: restore of a real Shelly through the command, any model other than the SHSW-25 through it (the image logic
  for the Shelly 1 and Plug S was verified earlier with `mkrestore.py`), a device with an OTA password, and the 4 MB layout
  (refused).

Restore in the browser (`site/restore.js`, the *Going back* card): the user drops Shelly's package (or a full backup,
optionally with their ESPHome `firmware.bin`) and the page builds the same image as `mkrestore.py`, with the stub and the
boot loader sector fetched from the site (`stub.bin`, and `eboot.bin`, the first sector of the bootstrap build, both
checked against the SHA-256 in `packages.json`). Nothing is uploaded; the user uploads the image with `esphome upload`
(there is no browser route into ESPHome's OTA: the protocol is raw TCP, and our firmware has no web server OTA).
Checked: 7 + 8 node tests (byte-for-byte against `mkrestore.py` for a stored zip, a deflated zip and a backup, SHA-256 against
`hashlib` across the padding boundaries, refusals, the page's table, IP field and drop flows against a stub DOM); every
official package I have (42): 32 give the identical image, the other 10 (other chips, the 4 MB layout, non-zip
downloads) are refused by both; real headless Chromium on an insecure plain-HTTP origin (no `crypto.subtle`), with a real
`drop` event: the stored and the deflated copy of the SHSW-25 package both give the SHA-256 `4161d147...` that
`mkrestore.py` gives. Not run on hardware: the image is the byte-identical one that was verified there, except that
the boot loader sector comes from the published bootstrap build instead of the device's own firmware; that sector is the
same in all 13 ESPHome 2026.10 builds on the server (including the restore images tested on the bench). A device on a much
older ESPHome (older Arduino core, older eboot) is not verified; dropping its own `firmware.bin` along with the package
takes the sector from there. The page does not check the size beyond a 480 KB rule of thumb for a dropped firmware
(the command computes it).

The stub banner used to print `__DATE__ __TIME__`, which made every build differ in six bytes. It now prints a fixed
version string; three builds (one a minute later) are byte-identical, and `stubbuild.py` produces the same bytes as the
script. This changes the stub's bytes but not its code; the layouts above were rerun with it, the other five bench models
were not.

## ESPHome OTA encryption and the adoption step (investigated 2026-12-07)

**What ESPHome is changing** (upstream: PRs 18489, 19396, 23791; the OTA docs; the 2026.10 release notes): 2026.9.0 added
Noise-encrypted OTA, whose key is the device's API key. 2026.10.0 added `allow_plaintext_upload` under `ota: encryption:`.
**2027.3.0 removes the plaintext fallback**: an upload that has an API key but meets a device that cannot offer encryption is
then refused. 2027.7.0 removes the OTA `password` (we never used one).

**Who is affected: only the adoption step.** The first OTA of the full configuration onto a freshly converted bootstrap. The
bootstrap and `generic.yaml` have `api:` without a key, so they cannot offer encryption. Not affected: the conversion itself
(Shelly's own updater), `shelly-esphome --bin/--yaml` (same), and `--restore --flash` (it uploads to adopted devices, which
have keys). How adoption writes its config (Device Builder 1.25.0, `generate_adoption_yaml`): `packages:`, `esphome:`, Wi-Fi, and an
API key, either one Home Assistant provisioned or one it mints; it never writes any `ota:` setting. So the adopted config
has an API key and no `ota: encryption:`, and today the upload "tries the api key, falling back to plaintext" with a warning.
After 2027.3.0 that is refused with: "An OTA encryption key is configured but the device did not offer encryption; refusing
to send the image in plaintext."

**Tested** (the Shelly 1 at .98, ESPHome 2026.10.2, config files that mimic an adoption, then removed; the unit ended on its
normal configuration):

| Step | Result |
| --- | --- |
| Put the unit in a bootstrap-like state (Wi-Fi, no API key) | OTA ok; the API offers no encryption, no entities |
| Install an adoption-shaped config whose package has a bare `ota: encryption:` and no migration option | **refused**, nothing changed on the unit |
| Same, with `allow_plaintext_upload: true` supplied by the package | OTA ok in plaintext with the notice "expected once, on the install that migrates a device which never encrypted"; the unit then offers encryption and runs the Shelly 1 entities |
| A second install of that config | OTA ok, encrypted; the "remove allow_plaintext_upload" banner appears |
| Install the normal published config again | OTA ok, encrypted: the unit is back on its normal configuration |
| `allow_plaintext_upload: false` in the user's own config | merges and validates: it overrides the package, so the banner can be silenced |
| An adoption config with no API key and the package's bare `encryption:` | fails validation: "'ota' encryption has no key and there is no 'api' encryption key to inherit" |

The refusal in the second row is the class that already exists today (an `encryption:` block present). The plain adoption config
(API key, no block) can only be refused once 2027.3.0 exists, so that part rests on ESPHome's docs ("after that step 1 is refused").

**The fix, and what it costs.** Put `ota: - platform: esphome` with `encryption:` and `allow_plaintext_upload: true` in every model
file and in `generic.yaml`. Adoption keeps working (the Device Builder's check for a package that "already encrypts" only reacts to
an OTA `key:` or an unreadable string, so it still mints the API key), and the adopted firmware requires encrypted OTA from the
first install on: the Wi-Fi password and API key in the image no longer travel in plaintext afterwards, which is better than today.
- It needs the uploading ESPHome to be **2026.10.0 or newer**; an older one rejects the unknown option and adoption fails with a
  validation error. (The latest stable is 2026.11.2; the 2026.12 beta is out.)
- Every later upload prints a seven-line banner telling the user to remove the option, which they cannot do inside a package. The
  override above silences it; removing the option from our files later does too (packages load from `main`, cached for a day).
- A bare `encryption:` needs an API key to inherit: if the dashboard cannot mint one (it warns "adopted without a key"), the config
  fails validation until the user adds a key. The README's `--yaml` example without any `api:` would hit this too.

**Alternatives considered.** A bootstrap with a runtime-provisioned key (Home Assistant pushes one): helps only users who adopt
through Home Assistant, not dashboard-only users. A shared key baked into the bootstrap: the dashboard's new key would not match, and
the rotation option `old_key:` (2026.12) would need that shared key to be public, which gives no confidentiality. The captive
portal's update page exists only while the setup access point is up. Serial flashing works but defeats the purpose.

**Recommendation, not done:** ship the fix about one release before 2027.3.0 (February 2027), with the 2026.10 requirement in the
README, the banner override documented, and the `--yaml` example given an `api:` key. Shipping it now would break adoption for
dashboards older than October 2026 two months early, for no gain until March.

**Decision (2026-12-07):** the owner will come back to this in February 2027, before ESPHome 2027.3.0. It only bites users whose
own ESPHome (the dashboard that does the adoption install) is 2027.3.0 or newer; our bootstrap, built in CI with the pinned
2026.10.2, is not the trigger and needs no change for it. A reminder is scheduled for 2027-02-08.

**Not tested:** the Device Builder's real adoption screen with the option in a package (the config merge and the uploader were),
and the behaviour of an ESPHome 2027.3 uploader (it does not exist yet).

## Publishing notes

- Licence: MIT for the repository (decided 2026-12-07; `LICENSE`, credits in `NOTICE.md`). The stub contains no ESPHome code
  (it is a separate program in the flash image, written against ESP8266 ROM functions and rboot's boot-config layout), so
  ESPHome's GPLv3 C++ does not reach it; an earlier suggestion of GPL for the stub was unnecessary. What the site serves
  is different: the firmware inside each package is an ESPHome build, GPLv3 for its C++ runtime, so `NOTICE.md` points to
  its source (ESPHome tag 2026.10.2 plus the bootstrap YAML) and the site footer links to it. A dual licence adds nothing:
  "GPL or MIT" is just MIT, and "MIT or Apache-2.0" would only add a patent grant. rboot is MIT and credited.
- Do not redistribute Shelly's firmware blobs; download the official package at
  build time and pin the SHA-256 of known versions.
- Related work: Nebensound/Shelly-for-ESPHome (two-stage, Mongoose-based
  migration firmware, Rust CLI, device reports). Talk to them before publishing.
