#!/bin/bash
# Refuse to continue unless the chip on the rehearsal port is the bench board (matched by MAC address).
# Bench scripts erase flash; the same port name may carry a real device's adapter after a re-plug.
# Usage: rig_guard.sh   (bench port from rig_port.sh; RIG_MAC, default the D1 mini's)
TTY=$("$(dirname "$0")/rig_port.sh") || exit 1; RIG_MAC=${RIG_MAC:-84:f3:eb:e3:c4:9c}
img=$(docker inspect esphome --format '{{.Config.Image}}'); gid=$(getent group dialout | cut -d: -f3)
mac=$(docker run --rm --user 1000:1000 --group-add "$gid" --device "$TTY" --entrypoint sh "$img" -c \
  "timeout 30 python3 -m esptool --chip esp8266 --port $TTY --baud 115200 --after hard-reset chip-id 2>&1" | tr -d '\r' | awk '/^MAC:/{print tolower($2); exit}')
if [ "$mac" != "$RIG_MAC" ]; then
  echo "rig guard: the chip on $TTY is '${mac:-not answering}', not the bench board ($RIG_MAC): refusing to continue" >&2; exit 1
fi
