#!/bin/bash
# Read the boot config and the two slot headers from the rig (resets the board).
# Usage: dump_state.sh [slot1_bytes]
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd); TTY=${TTY:-/dev/ttyUSB1}; n=${1:-4096}
[ "$TTY" != /dev/ttyUSB0 ] || { echo "refusing: ttyUSB0 belongs to another device on the author's server" >&2; exit 1; }
img=$(docker inspect esphome --format '{{.Config.Image}}'); gid=$(getent group dialout | cut -d: -f3)
mkdir -p "$here/build/dumps"
run(){ docker run --rm --user 1000:1000 --group-add "$gid" --device "$TTY" -v "$here":/work --entrypoint python3 "$img" -m esptool --port "$TTY" --baud 460800 "$@" >/dev/null 2>&1; }
run read-flash 0x1000 4096 /work/build/dumps/bootcfg.bin
run read-flash 0x108000 "$n" /work/build/dumps/slot1.bin
python3 - "$here/build/dumps" <<'PY'
import struct, sys
d=sys.argv[1]; c=open(d+'/bootcfg.bin','rb').read()
m,v,mode,cur,gpio,cnt,prev,first,att,upd=struct.unpack('<10B',c[:10]); roms=struct.unpack('<4I',c[12:28]); sz=struct.unpack('<4I',c[28:44])
print(f'boot config: magic {m:#x} current {cur} previous {prev} count {cnt} first_boot {first} attempts {att} fw_updated {upd}')
print(f'  roms {[hex(x) for x in roms[:cnt]]} sizes {[hex(x) for x in sz[:cnt]]}')
PY
