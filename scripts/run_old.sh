#!/bin/bash
# Forward test from older stock firmware versions of one model (zips from the community archive,
# kept under ~/rehearsal/old-fw/). Usage: run_old.sh MODEL version...   e.g. run_old.sh SHSW-25 v1.9.0 v1.10.4
cd "$(dirname "$0")/.."
model=$1; shift
for v in "$@"; do python3 scripts/model_test.py "$model" --zip "$HOME/rehearsal/old-fw/${model}_$v.zip" --label "$v" || true; done
echo "ALL DONE"
