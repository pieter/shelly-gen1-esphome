#!/bin/bash
# Build the stub with the ESP8266 compiler (xtensa-lx106-elf-gcc) and esptool.
# Usage: build_stub.sh <name> [source.c ...]   (default source: <name>.c)
# Compiles the sources with stub/stub.ld and writes build/<name>.{elf,map,bin}.
#
# Two modes:
#   default      run inside the running ESPHome container (which has the compiler); on the rehearsal server
#   LOCAL=1      run here (CI): needs the compiler on PATH or in CC, and `python3 -m esptool`.
#                ESPHome downloads the compiler when it compiles anything (`pip install esphome; esphome
#                compile ...`); it ends up under ~/.cache/esphome/arduino8266/toolchains/*/bin.
set -euo pipefail
name=${1:?usage: build_stub.sh <name> [source.c ...]}
shift
srcs=${*:-$name.c}
here=$(cd "$(dirname "$0")/.." && pwd)

build='
  CC=${CC:-$(ls "$HOME"/.cache/esphome/arduino8266/toolchains/*/bin/xtensa-lx106-elf-gcc /root/.cache/esphome/arduino8266/toolchains/*/bin/xtensa-lx106-elf-gcc 2>/dev/null | head -1)}
  [ -n "$CC" ] || CC=$(command -v xtensa-lx106-elf-gcc || true)
  [ -n "$CC" ] || CC=$(find "$HOME/.cache" "$HOME/.platformio" -name xtensa-lx106-elf-gcc -type f 2>/dev/null | head -1)
  [ -n "$CC" ] || { echo "no xtensa-lx106-elf-gcc found (set CC)" >&2; exit 1; }
  objs=""
  for s in '"$srcs"'; do
    $CC -std=gnu99 -Os -g -Wall -Wextra -ffreestanding -fno-builtin -nostdlib \
        -mlongcalls -mno-text-section-literals -ffunction-sections -fdata-sections \
        -c $s -o ${s%.c}.o
    objs="$objs ${s%.c}.o"
  done
  $CC -nostdlib -nostartfiles -Wl,--no-check-sections -Wl,--gc-sections \
      -Wl,-Map='"$name"'.map -T stub.ld $objs -o '"$name"'.elf -lgcc
  # esptool names ESP8266 output <prefix>0x00000.bin (plus 0x10000 if there were irom sections)
  python3 -m esptool --chip esp8266 elf2image --flash-mode dio --flash-freq 40m \
      --flash-size 2MB --output '"$name"'.out '"$name"'.elf >/dev/null
  test ! -e '"$name"'.out0x10000.bin || { echo "unexpected irom segment" >&2; exit 1; }
  mv '"$name"'.out0x00000.bin '"$name"'.bin
  ls -l '"$name"'.elf '"$name"'.bin | sed "s/^/  /"
'

mkdir -p "$here/build"
if [ -n "${LOCAL:-}" ]; then
  tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
  cp -r "$here/stub/." "$tmp/"
  (cd "$tmp" && sh -ec "$build")
  for f in "$name.elf" "$name.map" "$name.bin"; do cp "$tmp/$f" "$here/build/$f"; done
else
  c=${ESPHOME_CONTAINER:-esphome}
  tmp=/tmp/stubbuild
  docker exec "$c" rm -rf "$tmp"
  docker exec "$c" mkdir -p "$tmp"
  docker cp "$here/stub/." "$c:$tmp/"
  docker exec -w "$tmp" "$c" sh -ec "$build"
  for f in "$name.elf" "$name.map" "$name.bin"; do docker cp "$c:$tmp/$f" "$here/build/$f"; done
fi
echo "built: $here/build/$name.bin ($(stat -c %s "$here/build/$name.bin") bytes)"
