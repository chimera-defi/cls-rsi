#!/usr/bin/env python3
"""Deterministic toy runner: outcomes depend only on the harness name."""
import json
import os

PASS = {
    "old": {"s1", "s2", "h1"},
    "new": {"f1", "f2", "s1", "s2", "h1", "h2"},
}


def main():
    with open(os.environ["CLSRSI_HARNESS"]) as f:
        harness = f.read().strip()
    with open(os.environ["CLSRSI_PROBES"]) as f:
        probes = [json.loads(line) for line in f if line.strip()]
    with open(os.environ["CLSRSI_OUT"], "w") as f:
        for p in probes:
            row = {"id": p["id"], "pass": p["id"] in PASS[harness], "applied": True, "tokens": 10}
            f.write(json.dumps(row) + "\n")


if __name__ == "__main__":
    main()
