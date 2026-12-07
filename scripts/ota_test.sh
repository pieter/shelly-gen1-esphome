#!/bin/bash
# Deliver a package through the stock updater and watch the board's serial port.
# Usage: ota_test.sh <package.zip> <name> [capture_seconds]
# Writes logs/<name>.log (readable lines), logs/<name>.log.raw, logs/<name>-http.log.
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd)
zip=${1:?usage: ota_test.sh <package.zip> <name> [seconds]}; name=${2:?}; secs=${3:-120}
SHELLY=${SHELLY_IP:-192.168.0.76}; HOST=${HOST_IP:-192.168.0.50}; PORT=${PORT:-8099}; TTY=${TTY:-/dev/ttyUSB1}
[ "$TTY" != /dev/ttyUSB0 ] || { echo "refusing: ttyUSB0 belongs to another device on the author's server" >&2; exit 1; }
img=$(docker inspect esphome --format '{{.Config.Image}}'); gid=$(getent group dialout | cut -d: -f3)
serve="$here/build/serve-$name"; mkdir -p "$here/logs" "$serve"; rm -f "$serve"/*; cp "$zip" "$serve/pkg.zip"
rm -f "$here/logs/$name".log* "$here/logs/$name-http.log"
docker rm -f stub-capture >/dev/null 2>&1 || true
docker run -d --rm --name stub-capture --user 1000:1000 --group-add "$gid" --device "$TTY" \
  -v "$here":/work --entrypoint python3 "$img" /work/tools/serial_capture.py "$TTY" "$secs" "/work/logs/$name.log" >/dev/null
(cd "$serve" && timeout $((secs + 20)) python3 -m http.server "$PORT" --bind "$HOST" > "$here/logs/$name-http.log" 2>&1 &)
sleep 3
echo "stock before: $(curl -s -m 3 "http://$SHELLY/shelly" | python3 -c 'import json,sys;d=json.load(sys.stdin);print(d["type"],d["fw"])')"
echo "trigger: $(curl -s -m 5 "http://$SHELLY/ota?url=http://$HOST:$PORT/pkg.zip" | cut -c1-80)"
docker wait stub-capture >/dev/null 2>&1 || sleep "$secs"
echo "--- HTTP ---"; sed 's/^/  /' "$here/logs/$name-http.log" | head -4
echo "stock after : $(curl -s -m 5 "http://$SHELLY/shelly" | python3 -c 'import json,sys;d=json.load(sys.stdin);print(d["type"],d["fw"])' 2>&1 | tail -1)"
