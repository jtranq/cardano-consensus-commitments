#!/usr/bin/env python3
"""Cross-check active stake roots from the pinned Conway checkpoints."""

import argparse
import csv
from fractions import Fraction
import json
import mmap
from pathlib import Path

import cbor2

from vectors import rows, u64


def skip(data):
    # Skip unrelated large CBOR fields without materialising the ledger.
    # This walks the trusted benchmark fixture, not arbitrary network input.
    i = data.tell()
    stack = [1]
    while stack:
        if stack[-1] == 0:
            stack.pop()
            continue
        x = data[i]
        i += 1
        if x == 255:
            if stack.pop() != -1:
                raise ValueError("unexpected break")
            continue
        if stack[-1] > 0:
            stack[-1] -= 1
        kind, n = x >> 5, x & 31
        if n == 31:
            stack.append(-1)
            continue
        if n >= 24:
            count = 1 << (n - 24)
            n = int.from_bytes(data[i:i+count], "big")
            i += count
        if kind in (2, 3):
            i += n
        elif kind in (4, 5):
            stack.append(n if kind == 4 else 2*n)
        elif kind == 6:
            stack.append(1)
    data.seek(i)


def expect(data, encoded):
    if data.read(len(encoded)) != encoded:
        raise ValueError(f"unexpected snapshot structure near {data.tell()}")


def distribution(data, fields=11, *, with_vrf=False):
    expect(data, b"\x82")
    skip(data)  # Individual delegators
    pools = cbor2.load(data)
    if any(len(k) != 28 or len(v) != fields for k, v in pools.items()):
        raise ValueError("unexpected pool record")
    return {
        k: (v[0], v[4]) if with_vrf else v[0]
        for k, v in pools.items() if v[fields-2] > 0
    }


def snapshot(path, epoch, *, with_vrf=False):
    if with_vrf and epoch != 639:
        raise ValueError("unverified VRF field layout")
    if epoch not in (639, 672, 674):
        raise ValueError("unsupported snapshot")
    with path.open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
        # The outer snapshot version and current era are specific to this file.
        expect(data, b"\x82\x01\x82\x87" if epoch in (639, 672) else b"\x82\x01\x83\x87")
        for _ in range(6):
            skip(data)
        expect(data, b"\x82")
        skip(data)  # Era start
        expect(data, b"\x82\x02\x84" if epoch in (639, 672) else b"\x82\x02\x83")
        skip(data)  # Tip
        expect(data, b"\x87" + cbor2.dumps(epoch))
        skip(data)
        skip(data)
        expect(data, b"\x84")
        skip(data)  # Chain accounts
        skip(data)  # LedgerState
        expect(data, b"\x84")  # SnapShots
        if epoch in (639, 672):
            mark = distribution(data, 10, with_vrf=with_vrf)
            active = distribution(data, 10, with_vrf=with_vrf)
        else:
            expect(data, b"\x83")  # MarkSnapShot
            mark = distribution(data)
            skip(data)
            skip(data)
            expect(data, b"\x82")  # SetSnapShot
            active = distribution(data)
        for _ in range(4 if epoch in (639, 672) else 5):  # Newer snapshots include the committee
            skip(data)
        current, total = cbor2.load(data)
        expected = {k: (v[1], v[2]) if with_vrf else v[1] for k, v in current.items()}
        if with_vrf and any(v[0] != Fraction(v[1], total) for v in current.values()):
            raise ValueError("active stake fraction mismatch")
        if expected != active or sum(v[1] for v in current.values()) != total:
            raise ValueError("set snapshot disagrees with active distribution")
    return {epoch: active, epoch+1: mark}


def measure(path):
    result = {}
    for epoch, weights in snapshot(path, 674).items():
        total = sum(weights.values())
        root = rows(4, [k + u64(v) for k, v in sorted(weights.items())], total)
        result[epoch] = dict(root=root.hex(), total=total, pools=len(weights))
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("state", type=Path)
    cli.add_argument("--compare", type=Path)
    args = cli.parse_args()
    reference = measure(args.state)
    if args.compare:
        with args.compare.open() as f:
            actual = [r["stakeRoot"] for r in csv.DictReader(f)]
        if actual != [reference[674]["root"]]*512 + [reference[675]["root"]]*512:
            raise ValueError("stake roots differ")
    print(json.dumps(reference, indent=2))
