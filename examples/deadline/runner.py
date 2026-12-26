"""A tiny harness: a list of regular expressions that should spot messages stating a deadline."""
import json
import os
import re

with open(os.environ["CLSRSI_HARNESS"]) as f:
    rules = [re.compile(line.strip(), re.I) for line in f if line.strip()]
with open(os.environ["CLSRSI_PROBES"]) as f:
    probes = [json.loads(line) for line in f]
with open(os.environ["CLSRSI_OUT"], "w") as f:
    for p in probes:
        flagged = any(r.search(p["input"]["text"]) for r in rules)
        f.write(json.dumps({"id": p["id"], "pass": flagged == p["input"]["deadline"]}) + "\n")
