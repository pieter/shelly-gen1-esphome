# Shelly Gen1 → ESPHome in a single OTA (working title)

Status: design and rehearsal rig only, no code yet. Last updated 2026-12-06.
Everything under "Verified facts" was read from sources or measured on the rig;
everything under "Design" and "Recoverability" is reasoning that still has to be
confirmed in simulation and on the rig.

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
`ttyUSB1`) running Shelly's official SHSW-25 v1.14.0 factory layout, written
with `esptool` (`erase-flash`, then the parts above, DIO / 40 MHz / 2 MB). It
boots the stock firmware (rBoot v1.2.1-cesanta1, Mongoose OS 2.20.0, SDK
3.0.6), joins Wi-Fi and answers as `SHSW-25`. Files: `~/rehearsal/shelly25-stock/`.
Never touch `ttyUSB0` on the server, that is the Zigbee coordinator.

## Design

### Package

A stock-style OTA zip. Take the official package for the model (fetched at build
time, never redistributed), keep `manifest.json`, `boot`, `boot_cfg`,
`rf_cal_data`, `sys_params` and the model's app name, and replace the `fw` part
with the stub image. Update the `fw` size and checksums in the manifest.

### Stub image

A plain `0xE9` ESP8266 image with an IRAM code segment and a DRAM data segment
and a correct XOR checksum, followed by the payload (the ESPHome `firmware.bin`).
A descriptor in the stub holds the payload offset, size and SHA-256. The stub
runs entirely from RAM, so it does not depend on which slot it lands in. It finds
its own slot from the boot config (`roms[current_rom]`). No Mongoose, no SDK
startup, ROM functions only.

### Boot sequence (to be confirmed on the rig)

1. The stock updater writes the package into the idle slot and flips the boot
   config (`is_first_boot = 1`).
2. Boot A: rboot starts the stub as an unconfirmed boot. The stub verifies the
   payload (read-only). If the package landed in slot 0, it copies itself and the
   payload into slot 1, then flips the boot config to slot 1 and resets.
   If it landed in slot 1, it continues directly.
3. Boot B (running from slot 1): verify again, then install the same way the
   Mongoose-based migration firmware does: save the new and old sector 0 and
   boot-config sectors behind the payload, move the image body to `0x2000..`,
   write the boot-config sector (`0x1000`), then sector 0 last, then reset.
4. eboot starts the ESPHome app at `0x1000`.

Why slot 1: the move to `0x0` overwrites slot 0 (ESPHome occupies up to roughly
`0x80000`). Running from slot 1 keeps the source intact, so every step before
the final sector can simply be repeated.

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

## Spike 1 results (rig, 2026-12-06)

A hello-world stub (plain `0xE9` image, 896 bytes, ROM functions only) plus a 1 KB
test payload, packaged as a stock-style zip and delivered with `/ota?url=`:

- The stock updater accepts a package whose `fw` part is our slot image. It wrote
  it byte-identical to the idle slot (slot 1 at `0x108000`) and recorded its size
  in the boot config (`roms_sizes[1] = 0x4430`).
- `roms_sizes[0] = 0xB2FF0`: the firmware-size limit is **733,168 bytes**.
- rboot validated and started our image. The boot config at that point:
  `current=1 previous=0 first_boot=1 attempts=1 fw_updated=1`.
- The stub runs fine from RAM: stack at `0x3ffffff0`, `ets_printf` and `SPIRead`
  work, and it can read the boot config and find its own payload header.
- After the stock-initiated reset the APB clock is 80 MHz. rboot's own messages
  come out garbled (its divider guess is wrong), so the stub must set the UART
  divider itself: `uart_div_modify(0, 80000000 / 115200)`.
- The hardware watchdog resets a spinning stub after about 28 seconds. rboot then
  sees an unconfirmed first boot and falls back to the stock firmware, which
  starts normally. A hung stub therefore recovers by itself.

Not yet exercised: `SPIWrite` / `SPIEraseSector` from the stub, SHA-256, the slot 0
case (needs stock to run from slot 1 first), and the install itself.

## Test plan

1. **Spike on the rig first.** A hello-world stub (plain `0xE9` image, prints a
   marker with ROM `ets_printf`, then idles) delivered through the stock
   `/ota?url=` path. Answers the biggest unknowns early: does the stock updater
   accept the package shape, does rboot validate and start our image from both
   slots, what state is the CPU in at the entry point, and does the first-boot
   fallback return to stock when the stub never confirms.
2. **Host simulator.** Compile the stub core for x86 against a flash model
   (sector erase/write, power cut injected at every flash operation and in the
   middle of one), a model of rboot (`check_image`, config handling, fallback)
   and of eboot. Invariant: from every cut point, repeated boots end in ESPHome
   or stock, except inside the sector-0 window.
3. **Rig, dry run.** Verify-only mode on the D1 mini.
4. **Rig, full install** of a minimal ESPHome bootstrap (about 350 KB).
5. **Rig, fault injection** with a smart plug (statistical) and, for exact
   points, a controller that cuts the board's supply after N flash operations.
6. **Reverse path.** Restore stock by an ordinary ESPHome OTA upload of a crafted
   flash image (bootloader + stock firmware + filesystem, gzip if needed).
7. Only then a real Shelly 2.5, with a full flash backup taken over serial first.

## Open questions

- (answered, spike 1) The stock updater accepts a modified `fw` part; the size limit
  is 733,168 bytes.
- (partly answered, spike 1) State at the entry point is fine for `SPIRead` and
  `ets_printf`; `SPIWrite` / `SPIEraseSector` still to be checked.
- What the relocation step should write into `previous_rom`, `is_first_boot`,
  `boot_attempts` and `fw_updated`.
- Whether the package may omit the `fs` part or carry a blank one.
- Differences between the D1 mini (4 MB flash, other flash chip, USB power) and a
  real Shelly 2.5.
- Other Gen1 models: boot-config address `0x7000` instead of `0x1000` (Dimmer 2,
  Plug S, Bulb, RGBW2 and others), app names, slot addresses.

## Publishing notes (not decided)

- Licence: ESPHome's C++ is GPLv3 and its Python is MIT, so GPL-3.0-or-later for
  the stub and MIT for the packaging tool fits the ecosystem. rboot is MIT
  (credit it). Undecided.
- Do not redistribute Shelly's firmware blobs; download the official package at
  build time and pin the SHA-256 of known versions.
- Related work: Nebensound/Shelly-for-ESPHome (two-stage, Mongoose-based
  migration firmware, Rust CLI, device reports). Talk to them before publishing.
