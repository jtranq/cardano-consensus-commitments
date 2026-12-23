#!/usr/bin/env python3
"""Independently replay the pinned net changes against the original packed outputs."""

import argparse
import csv
import hashlib
import json
from pathlib import Path
import struct

from buckets import histogram
from updates import ROOT, TRACE
from verify import digest

WIDTH = 1 << 18


def apply(bodies, hashes, changes):
    touched = set()
    for key, value in changes:
        i = int.from_bytes(key[:3], "big") >> 6
        body = bodies[i]
        records = {body[j:j+34]: body[j+34:j+66] for j in range(0, len(body), 66)}
        if value:
            if key in records:
                raise ValueError("duplicate insertion")
            records[key] = digest(7, value)
        else:
            del records[key]
        bodies[i] = b"".join(k + h for k, h in sorted(records.items()))
        touched.add(WIDTH + i)
    for i in touched:
        hashes[i] = digest(8, bodies[i-WIDTH])
    while touched and 1 not in touched:
        touched = {i//2 for i in touched}
        for i in touched:
            hashes[i] = digest(9, hashes[2*i], hashes[2*i+1])
    return hashes[1].hex()


def reference(tables, trace, output):
    data = trace.read_bytes()
    if hashlib.sha256(data).hexdigest() != TRACE:
        raise ValueError("Unexpected net changes")
    bodies = [b""] * WIDTH
    counts, root = histogram(tables, bodies)
    initial = json.loads((ROOT / "results/index.json").read_text())
    if (sum(counts), root) != (initial["entries"], initial["root"]):
        raise ValueError("Wrong ledger checkpoint")
    hashes = [None] * WIDTH + [digest(8, b) for b in bodies]
    for i in range(WIDTH-1, 0, -1):
        hashes[i] = digest(9, hashes[2*i], hashes[2*i+1])
    if hashes[1].hex() != root:
        raise ValueError("Initial tree mismatch")
    offset = 6
    with output.open("w") as f:
        writer = csv.writer(f)
        writer.writerow(["slot", "changes", "utxoRoot"])
        while offset < len(data):
            slot, n = struct.unpack_from(">QI", data, offset)
            offset += 12
            delta = []
            for _ in range(n):
                key, size = struct.unpack_from(">34sI", data, offset)
                offset += 38
                delta.append((key, data[offset:offset+size]))
                offset += size
            writer.writerow([slot, n, apply(bodies, hashes, delta)])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("work", type=Path)
    cli.add_argument("runs", type=Path)
    args = cli.parse_args()
    reference(args.work / "db/ledger/205977556/tables", args.runs / "deltas.bin",
              args.runs / "reference-roots.csv")
