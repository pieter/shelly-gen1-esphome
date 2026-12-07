# Notices

The code and documentation in this repository are under the MIT licence ([LICENSE](LICENSE)). This file lists what
else is in or behind it.

## The ESPHome firmware inside the packages

Every package on <https://shelly.frim.nl> carries an ESPHome firmware, built in CI (`.github/workflows/site.yml`) from
`bootstrap/shelly-gen1-bootstrap.yaml` with ESPHome 2026.10.2. It is an unmodified ESPHome build, except that the
adoption URL is patched into the binary. ESPHome's C++ runtime is licensed under **GPL-3.0**; its Python code and the
rest are MIT ([ESPHome's licence](https://github.com/esphome/esphome/blob/2026.10.2/LICENSE)). The firmware also contains
the Arduino core for ESP8266 (LGPL-2.1) and other libraries under their own licences.

**Corresponding source** of that firmware: ESPHome at the tag
[2026.10.2](https://github.com/esphome/esphome/tree/2026.10.2) and the YAML in this repository.

The stub is a separate program in the same flash image. It is not linked with ESPHome and contains none of its code;
that is why it can be MIT. A firmware you give to `shelly-esphome` keeps whatever licence it has: this project only
wraps it.

## rboot

The stub reads the boot configuration of [rboot](https://github.com/raburton/rboot) as the Shelly firmware uses it
(the layout of `struct rboot_config`, from Cesanta's fork), and calls ESP8266 ROM functions at the addresses listed in
that fork's `rboot_rom.ld`. No rboot source is copied. rboot is under the MIT licence:

> The MIT License (MIT)
>
> Copyright (c) 2015 Richard A Burton (richardaburton@gmail.com)
>
> Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
> documentation files (the "Software"), to deal in the Software without restriction, including without limitation the
> rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit
> persons to whom the Software is furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in all copies or substantial portions of the
> Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
> WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
> COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
> OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## ESPHome device database

The GPIO numbers and component values in `models/` (for the Shelly 2.5: pins, the NTC and divider values) come from the
[ESPHome device database](https://devices.esphome.io/devices/Shelly-25), whose repository is GPL-3.0. They are hardware
facts; the YAML in `models/` is arranged and written for this project, with its own names and structure.

## Shelly

Shelly is a trademark of Allterco. This project is not affiliated with Allterco or Shelly. No Shelly firmware is included
in this repository or served by the site. The restore images are built on your own computer, in your browser or with
the command, from a package you get from Shelly or from a backup of your own device, and are for your own use.
