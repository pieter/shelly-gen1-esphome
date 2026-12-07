#!/bin/bash
# Reverse-path test on the rehearsal board: put the ESPHome bootstrap on it over serial,
# upload a restore image through ESPHome's own OTA (exactly what a user would do), and
# capture the serial output.
# Usage: [SKIP_BOOTSTRAP=1] restore_test.sh <restore-image.bin> <log name> [capture_seconds]
# Needs build/rig-secrets.txt (api_key, ota_password of the bootstrap build) and the
# ESPHome container's Wi-Fi secrets. Writes logs/<name>.log.
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd)
image=${1:?usage: restore_test.sh <restore-image.bin> <name> [seconds]}; name=${2:?}; secs=${3:-150}
TTY=${TTY:-/dev/ttyUSB1}; SHELLY=${SHELLY_IP:-192.168.0.76}
[ "$TTY" != /dev/ttyUSB0 ] || { echo "refusing: ttyUSB0 belongs to another device on the author's server" >&2; exit 1; }
"$(dirname "$0")/rig_guard.sh" || exit 1
img=$(docker inspect esphome --format '{{.Config.Image}}'); gid=$(getent group dialout | cut -d: -f3)
docker rm -f stub-capture >/dev/null 2>&1 || true

if [ -z "${SKIP_BOOTSTRAP:-}" ]; then
echo "1. ESPHome bootstrap onto the board over serial"
docker run --rm --user 1000:1000 --group-add "$gid" --device "$TTY" -v "$here/build":/b:ro --entrypoint python3 "$img" \
  -m esptool --port "$TTY" --baud 460800 write-flash 0x0 /b/esphome-bootstrap.bin 2>&1 | grep -E "Wrote|Hash|rror" | sed 's/^/  /'
echo "2. waiting for ESPHome's OTA port"
for i in $(seq 60); do (exec 3<>/dev/tcp/$SHELLY/8266) 2>/dev/null && break; sleep 2; done
(exec 3<>/dev/tcp/$SHELLY/8266) 2>/dev/null || { echo "ESPHome did not come up" >&2; exit 1; }
sleep 3
else echo "1-2. (SKIP_BOOTSTRAP: using whatever ESPHome firmware runs on the board; it must use the rig's OTA password)"; fi

python3 - <<PY | docker exec -i esphome sh -c 'cat > /config/zz-shelly-rig.yaml'
d = dict(l.strip().split("=", 1) for l in open("$here/build/rig-secrets.txt") if "=" in l)
print(f'''esphome:
  name: shelly-rig
esp8266:
  board: esp01_1m
wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password
api:
  encryption:
    key: "{d['api_key']}"
ota:
  - platform: esphome
    password: "{d['ota_password']}"
''')
PY
docker cp "$image" esphome:/tmp/restore-image.bin
docker run -d --rm --name stub-capture --user 1000:1000 --group-add "$gid" --device "$TTY" -v "$here":/work \
  --entrypoint python3 "$img" /work/tools/serial_capture.py "$TTY" "$secs" "/work/logs/$name.log" >/dev/null
sleep 2
echo "3. uploading the restore image through ESPHome OTA"
docker exec esphome esphome upload /config/zz-shelly-rig.yaml --device "$SHELLY" --file /tmp/restore-image.bin 2>&1 \
  | grep -aE "Compressed|OTA|rror" | sed 's/^/  /' || true
docker exec esphome sh -c 'rm -f /config/zz-shelly-rig.yaml /tmp/restore-image.bin; rm -rf /config/.esphome/build/shelly-rig /config/.esphome/storage/zz-shelly-rig.yaml.json'
echo "4. capturing for ${secs}s (log: logs/$name.log)"
docker wait stub-capture >/dev/null 2>&1 || sleep "$secs"
grep -a "stub\]\|@cp\|rst cause\|wdt reset\|rBoot\|Booting\|SPIFFS\|FS init\|size .*used\|Switching" "$here/logs/$name.log" | cut -c1-160
