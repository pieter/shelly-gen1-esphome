#!/bin/bash
# Build and run the host tests inside the ESPHome container (it has a native gcc).
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd); c=${ESPHOME_CONTAINER:-esphome}; tmp=/tmp/hosttest
fx=$(mktemp -d); trap 'rm -rf "$fx"' EXIT
python3 "$here/test/make_fixtures.py" "$fx" >/dev/null
docker exec "$c" rm -rf "$tmp"; docker exec "$c" mkdir -p "$tmp/test"
docker cp "$here/stub" "$c:$tmp/stub"; docker cp "$here/test/host_test.c" "$c:$tmp/test/"; docker cp "$fx" "$c:$tmp/fixtures"
docker exec -w "$tmp" "$c" sh -ec '
  flags="-O1 -g -Wall -Wextra -std=gnu99"
  if echo "int main(){return 0;}" | gcc -fsanitize=address,undefined -x c - -o /tmp/san_probe 2>/dev/null; then flags="$flags -fsanitize=address,undefined"; echo "(sanitizers on)"; else echo "(no sanitizers available)"; fi
  gcc $flags stub/core.c stub/sha256.c test/host_test.c -o host_test
  ./host_test fixtures '"${*:-}"'
'
