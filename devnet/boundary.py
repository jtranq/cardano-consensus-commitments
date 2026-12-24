"""Recompute the two roots around the devnet's second epoch boundary."""

import argparse
from pathlib import Path

import cbor2

from cluster import MAGIC, read, write
from measure import blocks, combine, distribution, h, trie


def extract(run):
    snapshots = read(run / "snapshots.json")
    for s in snapshots.values():
        for entry in [s["total"], *s["pools"].values()]:
            amount = entry["stakeSet"]
            entry.clear()
            entry["stakeSet"] = amount
    chain = sorted(blocks(run / "edge/db"), key=lambda b: b[1][0])
    first = next(i for i, (_, body, *_) in enumerate(chain) if body[1] >= 200)
    return [
        dict(
            header=raw.hex(),
            transactions=[tx.hex() for tx in ids],
            snapshot=snapshots[str(body[1] // 100)],
        )
        for _, body, raw, ids in chain[first - 1 : first + 1]
    ]


def verify(pair, anchor):
    # The hash of the second signed header binds the previous header too.
    # Establishing that the anchor was adopted is outside this calculation.
    if len(pair) != 2:
        raise ValueError("expected two adjacent headers")
    previous = None
    roots = []
    for epoch, item in enumerate(pair, start=1):
        raw = bytes.fromhex(item["header"])
        body, _ = cbor2.loads(raw)
        if len(body) != 11 or body[1] // 100 != epoch:
            raise ValueError("expected a committed devnet header at the second boundary")
        if previous is not None and body[2] != previous:
            raise ValueError("broken parent link")
        previous = h(raw)
        ids = [bytes.fromhex(x) for x in item["transactions"]]
        if any(len(tx) != 32 for tx in ids):
            raise ValueError("invalid transaction ID")
        stake = distribution(item["snapshot"])
        digest = combine(MAGIC, body[1], epoch, trie(ids), stake)
        if body[10] != digest:
            raise ValueError("incorrect commitment")
        roots.append((body[1], digest.hex()))
    if previous != bytes.fromhex(anchor):
        raise ValueError("wrong header hash")
    return roots


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", type=Path)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--anchor", help="independently obtained hash of the second header")
    source.add_argument("--extract", type=Path, help="export from one retained enabled trial")
    args = parser.parse_args()
    if args.extract:
        pair = extract(args.extract)
        key = h(bytes.fromhex(pair[1]["header"])).hex()
        verify(pair, key)
        write(args.sample, pair)
        print("Second header hash", key)
    else:
        for slot, root in verify(read(args.sample), args.anchor):
            print("Slot", slot, "root", root)
