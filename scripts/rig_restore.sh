#!/bin/bash
# Put the rehearsal board back to its golden state: Shelly stock firmware with the
# home Wi-Fi settings already in its filesystem (no phone step needed).
# The golden image contains the Wi-Fi password, so it lives outside the repository.
# Usage: rig_restore.sh [golden_image]
set -euo pipefail
GOLDEN=${1:-$HOME/rehearsal/golden/rig-stock-clean-2MiB.bin}
TTY=${TTY:-/dev/ttyUSB1}; SHELLY=${SHELLY_IP:-192.168.0.76}
[ "$TTY" != /dev/ttyUSB0 ] || { echo "refusing: ttyUSB0 belongs to another device on the author's server" >&2; exit 1; }
"$(dirname "$0")/rig_guard.sh" || exit 1
[ -r "$GOLDEN" ] || { echo "golden image not found: $GOLDEN" >&2; exit 1; }
img=$(docker inspect esphome --format '{{.Config.Image}}'); gid=$(getent group dialout | cut -d: -f3)
docker rm -f stub-capture >/dev/null 2>&1 || true
run(){ docker run --rm --user 1000:1000 --group-add "$gid" --device "$TTY" -v "$(dirname "$GOLDEN")":/golden:ro \
  --entrypoint python3 "$img" -m esptool --port "$TTY" --baud 460800 "$@" 2>&1 | grep -E "Erasing|erased|Wrote|Hash of data|rror|Fail" | sed 's/^/  /'; }
run erase-flash
run write-flash 0x0 "/golden/$(basename "$GOLDEN")"
echo "waiting for the board on the network..."
for i in $(seq 60); do
  if r=$(curl -s -m 2 "http://$SHELLY/shelly" 2>/dev/null) && [ -n "$r" ]; then
    echo "$r" | python3 -c 'import json,sys;d=json.load(sys.stdin);print("  up:", d["type"], d["fw"])' 2>/dev/null && { echo "  (after about $((i*2)) s of polling)"; exit 0; }
  fi
  sleep 2
done
echo "board did not come back on $SHELLY within 2 minutes" >&2; exit 1
