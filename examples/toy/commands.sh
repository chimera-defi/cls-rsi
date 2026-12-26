#!/bin/sh
# End-to-end toy trials. Run from the repository root.
set -e
python3 clsrsi.py trial wake \
  --probes examples/toy/probes.jsonl \
  --runner "python3 examples/toy/runner.py" \
  --old examples/toy/harness_old.txt \
  --new examples/toy/harness_new.txt \
  --dir examples/toy/out-wake

python3 clsrsi.py trial sleep \
  --probes examples/toy/probes.jsonl \
  --runner "python3 examples/toy/runner.py" \
  --old examples/toy/harness_old.txt \
  --new examples/toy/harness_new.txt \
  --dir examples/toy/out-sleep
