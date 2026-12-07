#!/bin/bash
# Run model_test.py for each model given, one after another (the rehearsal board is a single resource).
cd "$(dirname "$0")/.."
for m in "$@"; do python3 scripts/model_test.py "$m" || true; done
echo "ALL DONE"
