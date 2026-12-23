#!/usr/bin/env python3
"""Cross-check ordered Tx ID roots using original mainnet CBOR bytes."""

import argparse
import csv
import hashlib
import io
from pathlib import Path
import struct

import cbor2

from vectors import rows


def transactions(data, offset):
    stream = io.BytesIO(data)
    stream.seek(offset)
    tag = stream.read(1)[0]
    if 128 <= tag < 152:
        count = tag - 128
    elif tag in (152, 153):
        count = int.from_bytes(stream.read(1 << (tag-152)), "big")
    elif tag == 159:
        count = None
    else:
        raise ValueError("missing transaction body array")
    ids = []
    while len(ids) != count:
        start = stream.tell()
        if count is None and data[start] == 255:
            break
        cbor2.load(stream)
        # Re-encoding the decoded CBOR can change a transaction's ID.
        ids.append(hashlib.blake2b(data[start:stream.tell()], digest_size=32).digest())
    return ids


def blocks(path):
    for n in ("09547", "09548"):
        data = (path / (n + ".chunk")).read_bytes()
        index = (path / (n + ".secondary")).read_bytes()
        for start, skip, length, slot in struct.iter_unpack(">QHH36xQ", index):
            if 206226640 < slot <= 206246905:
                ids = transactions(data, start + skip + length)
                yield slot, len(ids), rows(1, ids).hex()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("immutable", type=Path)
    cli.add_argument("--compare", type=Path)
    args = cli.parse_args()
    reference = list(blocks(args.immutable))
    if len(reference) != 1024:
        raise ValueError("wrong block window")
    print(f"{len(reference)} blocks, {sum(row[1] for row in reference)} transactions")
    print("First and last blocks", reference[0], reference[-1])
    if args.compare:
        with args.compare.open() as f:
            actual = [(int(r["slot"]), r["txRoot"]) for r in csv.DictReader(f)]
        if actual != [(s, h) for s, _, h in reference]:
            raise ValueError("transaction subtree mismatch")
        print("All transaction roots matched")
