#!/usr/bin/env python3
"""Measure bucket occupancy on the pinned in-memory snapshot without a node."""

from array import array
from collections import Counter
from pathlib import Path
import argparse
import json
import mmap

from verify import digest


def histogram(path, bodies=None):
    counts = array("I", [0]) * (1 << 22)
    with path.open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
        # The v1 table file is a single indefinite map of packed byte strings.
        if data[:2] != b"\x81\xbf" or data[-1:] != b"\xff":
            raise ValueError("expected the pinned v1 tables file")
        i = 2
        leaves = [digest(8)] * (1 << 18)
        records = bytearray()
        current = 0
        previous = b""
        while i < len(data)-1:
            if data[i:i+2] != b'\x58\x22':
                raise ValueError("expected a 34-byte key")
            key = data[i+2:i+36]
            if key <= previous:
                raise ValueError("unsorted snapshot")
            previous = key
            prefix = int.from_bytes(key[:3], "big") >> 2
            counts[prefix] += 1
            if current != prefix >> 4:
                leaves[current] = digest(8, records)
                if bodies is not None:
                    bodies[current] = bytes(records)
                records.clear()
                current = prefix >> 4
            i += 36
            kind = data[i]
            i += 1
            if 64 <= kind < 88:
                size = kind - 64
            elif 88 <= kind <= 91:
                width = 1 << (kind - 88)
                size = int.from_bytes(data[i:i+width], "big")
                i += width
            else:
                raise ValueError("expected a packed TxOut")
            records.extend(key)
            records.extend(digest(7, data[i:i+size]))
            i += size
        if i != len(data)-1:
            raise ValueError("truncated file")
        leaves[current] = digest(8, records)
        if bodies is not None:
            bodies[current] = bytes(records)
    while len(leaves) > 1:
        leaves = [digest(9, l, r) for l, r in zip(leaves[::2], leaves[1::2])]
    return counts, leaves[0].hex()


def measure(path):
    counts, root = histogram(path)
    n = sum(counts)
    sizes = {}
    for depth in range(22, 15, -1):
        freq = Counter(counts)
        # Sample live outputs uniformly. Larger buckets occur more often.
        def percentile(p):
            cumulative = 0
            for k in sorted(freq):
                cumulative += freq[k] * k
                if cumulative * 100 >= p * n:
                    return depth * 32 + k * 66
        sizes[depth] = {"p50": percentile(50), "p95": percentile(95),
                        "p99": percentile(99), "max": percentile(100)}
        counts = array("I", (a+b for a, b in zip(counts[::2], counts[1::2])))
    return {"root": root, "outputs": n, "indexBytes": n*66, "proofBytes": sizes}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("tables", type=Path)
    print(json.dumps(measure(cli.parse_args().tables), indent=2))
