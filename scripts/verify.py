#!/usr/bin/env python3
"""Check three inclusion claims under a separately supplied research root."""

import argparse
import hashlib
import json
from pathlib import Path


def u64(n):
    return n.to_bytes(8, "big")


def digest(tag, *fields):
    return hashlib.blake2b(bytes([tag]) + b"".join(fields), digest_size=32).digest()


def combine(network, slot, epoch, tx, utxo, stake):
    if any(len(x) != 32 for x in (tx, utxo, stake)):
        raise ValueError("wrong digest length")
    return digest(0, b"cardano-commitments/v0", u64(network), u64(slot),
                  u64(epoch), tx, utxo, stake)


def row(tag, position, total, value, path):
    n = int.from_bytes(path[1:9], "big")
    if (len(value) != {1: 32, 4: 36}[tag] or not 0 <= position < n
            or path[:25] != bytes([tag]) + u64(n) + u64(total) + u64(position)):
        raise ValueError("bad row")
    h = digest(tag, u64(position), value)
    offset, width = 25, n
    while width > 1:
        if (position ^ 1) < width:
            sibling = path[offset:offset+32]
            if len(sibling) != 32:
                raise ValueError("missing sibling")
            h = digest(tag+1, sibling, h) if position % 2 else digest(tag+1, h, sibling)
            offset += 32
        position //= 2
        width = (width + 1) // 2
    if offset != len(path):
        raise ValueError("unexpected sibling")
    return digest(tag+2, u64(n), u64(total), h)


def output(key, value, proof):
    bucket = proof[576:]
    if len(key) != 34 or len(bucket) % 66:
        raise ValueError("bad bucket")
    if key + digest(7, value) not in (bucket[i:i+66] for i in range(0, len(bucket), 66)):
        raise ValueError("missing output")
    h = digest(8, bucket)
    prefix = int.from_bytes(key[:3], "big") >> 6
    for i in range(18):
        sibling = proof[i*32:i*32+32]
        h = digest(9, sibling, h) if prefix >> i & 1 else digest(9, h, sibling)
    return h


def verify(data, trusted_root):
    def raw(field):
        return bytes.fromhex(data[field])
    tx = row(1, data["txIndex"], 0, raw("txId"), raw("txProof"))
    stake = row(4, data["stakeIndex"], data["total"], raw("poolId") + u64(data["lovelace"]),
                raw("stakeProof"))
    utxo = output(raw("key"), raw("output"), raw("outputProof"))
    calculated = combine(data["network"], data["slot"], data["epoch"], tx, utxo, stake)
    if ((tx, utxo, stake) != (raw("transactions"), raw("utxo"), raw("stake"))
            or calculated != trusted_root or raw("root") != trusted_root):
        raise ValueError("commitment mismatch")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("file", type=Path)
    cli.add_argument("--root", required=True, type=bytes.fromhex)
    args = cli.parse_args()
    verify(json.loads(args.file.read_text()), args.root)
    print("Three inclusions verified against supplied root")
