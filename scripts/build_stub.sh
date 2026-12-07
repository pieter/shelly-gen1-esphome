#!/bin/bash
# Build the stub inside the running ESPHome container, which already has the
# ESP8266 compiler (xtensa-lx106-elf-gcc) and esptool. Usage: build_stub.sh <name>
# Usage: build_stub.sh <name> [source.c ...]   (default source: <name>.c)
# Compiles the sources with stub/stub.ld and writes build/<name>.{elf,map,bin}.
set -euo pipefail
name=${1:?usage: build_stub.sh <name> [source.c ...]}
shift
srcs=${*:-$name.c}
here=$(cd "$(dirname "$0")/.." && pwd)
c=${ESPHOME_CONTAINER:-esphome}
tmp=/tmp/stubbuild

docker exec "$c" rm -rf "$tmp"
docker exec "$c" mkdir -p "$tmp"
docker cp "$here/stub/." "$c:$tmp/"

docker exec -w "$tmp" "$c" sh -ec '
  CC=$(ls /root/.cache/esphome/arduino8266/toolchains/*/bin/xtensa-lx106-elf-gcc | head -1)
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
for f in "$name.elf" "$name.map" "$name.bin"; do
  docker cp "$c:$tmp/$f" "$here/build/$f"
done
echo "built: $here/build/$name.bin ($(stat -c %s "$here/build/$name.bin") bytes)"
