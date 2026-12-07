#!/bin/bash
# For each version: downgrade the rehearsal board through the stock updater, then run the forward test.
cd "$(dirname "$0")/.."
for v in "$@"; do
  if python3 scripts/downgrade.py "$HOME/rehearsal/old-fw/SHSW-25_$v.zip"; then
    sleep 5; python3 scripts/model_test.py SHSW-25 --no-flash --label "downgraded-$v" || true
  else echo "SHSW-25-downgraded-$v: could not reach this version through the stock updater"; fi
done
echo "ALL DONE"
