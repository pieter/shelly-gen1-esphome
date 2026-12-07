#!/bin/bash
# Build and run the host tests (simulated flash, sanitizers when available).
# Default: inside the ESPHome container (it has a native gcc; the rehearsal server has none).
# LOCAL=1: with the gcc on this machine (CI).
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd)
fx=$(mktemp -d); trap 'rm -rf "$fx"' EXIT
python3 "$here/test/make_fixtures.py" "$fx" >/dev/null
run='
  flags="-O1 -g -Wall -Wextra -std=gnu99"
  if echo "int main(){return 0;}" | gcc -fsanitize=address,undefined -x c - -o /tmp/san_probe 2>/dev/null; then flags="$flags -fsanitize=address,undefined"; echo "(sanitizers on)"; else echo "(no sanitizers available)"; fi
  gcc $flags stub/core.c stub/sha256.c test/host_test.c -o host_test
  ./host_test fixtures '"${*:-}"'
'
if [ -n "${LOCAL:-}" ]; then
  tmp=$(mktemp -d); trap 'rm -rf "$fx" "$tmp"' EXIT
  cp -r "$here/stub" "$tmp/stub"; mkdir "$tmp/test"; cp "$here/test/host_test.c" "$tmp/test/"; cp -r "$fx" "$tmp/fixtures"
  cd "$tmp" && sh -ec "$run"
else
  c=${ESPHOME_CONTAINER:-esphome}; tmp=/tmp/hosttest
  docker exec "$c" rm -rf "$tmp"; docker exec "$c" mkdir -p "$tmp/test"
  docker cp "$here/stub" "$c:$tmp/stub"; docker cp "$here/test/host_test.c" "$c:$tmp/test/"; docker cp "$fx" "$c:$tmp/fixtures"
  docker exec -w "$tmp" "$c" sh -ec "$run"
fi
