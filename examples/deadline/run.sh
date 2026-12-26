#!/bin/sh
# Put two edits of the same harness through both gates.
cd "$(dirname "$0")" || exit 2
for edit in broad narrow; do
  for gate in wake sleep; do
    echo "== $edit, $gate gate"
    python3 ../../clsrsi.py trial $gate --probes probes.jsonl --runner "python3 runner.py" \
      --old old.txt --new $edit.txt --dir out/$edit-$gate
    echo "exit $?"
  done
done
