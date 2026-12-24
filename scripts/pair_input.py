#!/usr/bin/env python3
"""Construct independent v1 vectors from raw Conway transaction bodies and ledger snapshots."""

import argparse
from collections import Counter
import csv
from hashlib import blake2b
from itertools import groupby
import json
from pathlib import Path
import struct

import cbor2

from stake import snapshot
from transactions import transactions
from vectors import rows, u64

START, END = 205199980, 206246905
MAGIC = 764824073


def h(data):
    return blake2b(data, digest_size=32).digest()


def nibbles(i):
    return bytes(int(d, 16) for d in cbor2.dumps(i, canonical=True).hex())


def trie(ids):
    def node(items):
        if not items:
            return []
        first = items[0][0]
        if len(items) == 1:
            return [2, first, items[0][1]]
        width = 0
        while len({k[width] for k, _ in items}) == 1:
            width += 1
        if width:
            return [1, first[:width], child([(k[width:], v) for k, v in items])]
        children = [None] * 16
        for digit, group in groupby(items, key=lambda p: p[0][0]):
            children[digit] = child([(k[1:], v) for k, v in group])
        return [0, children]

    def child(items):
        return h(cbor2.dumps(node(items), canonical=True))

    return child([(nibbles(i), tx) for i, tx in enumerate(ids)])


def combine(magic, slot, epoch, tx, pools):
    return h(b"\x00cardano-commitments/v1" + struct.pack(">QQQ", magic, slot, epoch)
             + b"\x01" + tx + b"\x02" + pools)


def generate(start, later, output):
    weights = {**snapshot(start / f"ledger/{START}/state", 672),
               **snapshot(later / "ledger/205977556/state", 674)}
    output.mkdir(parents=True, exist_ok=True)
    counts = Counter()
    stats = {}
    with (output / "events.bin").open("wb") as f, (output / "reference.csv").open("w") as r:
        writer = csv.writer(r)
        writer.writerow(["slot", "epoch", "transactions", "root", "txRoot", "stakeRoot"])
        f.write(struct.pack(">4sII", b"CCP1", MAGIC, len(weights)))
        for epoch, dist in sorted(weights.items()):
            total = sum(dist.values())
            ordered = [k+u64(v) for k, v in sorted(dist.items())]
            f.write(struct.pack(">QQI", epoch, total, len(ordered)))
            f.write(b"".join(ordered))
            stats[epoch] = dict(pools=len(dist), total=total, root=rows(4, ordered, total).hex())
        previous = START
        for number in range(9498, 9549):
            base = start / "immutable" / f"{number:05d}"
            data = base.with_suffix(".chunk").read_bytes()
            index = base.with_suffix(".secondary").read_bytes()
            for offset, skip, length, slot in struct.iter_unpack(">QHH36xQ", index):
                if not START < slot <= END:
                    continue
                if slot <= previous:
                    raise ValueError("unordered blocks")
                previous = slot
                epoch = 675 + (slot - 206236800) // 432000
                ids = transactions(data, offset + skip + length)
                tx = trie(ids)
                stake = bytes.fromhex(stats[epoch]["root"])
                top = combine(MAGIC, slot, epoch, tx, stake)
                f.write(struct.pack(">QQI", slot, epoch, len(ids)) + b"".join(ids))
                writer.writerow([slot, epoch, len(ids), top.hex(), tx.hex(), stake.hex()])
                counts[epoch] += 1
    if previous != END or sum(counts.values()) != 51770:
        raise ValueError("incomplete window")
    for e in stats:
        stats[e]["blocks"] = counts[e]
    (output / "epochs.json").write_text(json.dumps(stats, indent=2) + "\n")
    print(counts)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("start", type=Path)
    cli.add_argument("later", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    generate(args.start, args.later, args.output)
