"""Rebuild the small v1 conformance corpus from public data."""

import argparse
import json
from pathlib import Path

import cbor2

from pair_input import h, nibbles, trie

ROOT = Path(__file__).resolve().parents[1]
VECTORS = ROOT / "specification/vectors"
BOUNDARY = ROOT / "results/devnet/boundary.json"


def write(directory, name, data):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_text(json.dumps(data, indent=2) + "\n")


def transaction_case(name, ids, positions):
    # Retain the encoded nodes for the selected openings only.
    nodes = {i: [] for i in positions}

    def build(group, depth):
        def digit(i):
            return keys[i][depth]

        if not group:
            node = []
        elif len(group) == 1:
            i = group[0]
            node = [2, keys[i][depth:], ids[i]]
        elif digit(group[0]) == digit(group[-1]):
            stop = depth + 1
            first, last = keys[group[0]], keys[group[-1]]
            while first[stop] == last[stop]:
                stop += 1
            node = [1, first[depth:stop], build(group, stop)]
        else:
            children = [None] * 16
            for d in sorted({digit(i) for i in group}):
                children[d] = build([i for i in group if digit(i) == d], depth + 1)
            node = [0, children]
        raw = cbor2.dumps(node, canonical=True)
        for i in nodes:
            if i in group:
                nodes[i].insert(0, raw.hex())
        return h(raw)

    keys = [nibbles(i) for i in range(len(ids))]
    root = build(list(range(len(ids))), 0)
    if root != trie(ids):
        raise ValueError("inconsistent transaction tree")
    return dict(
        name=name,
        ids=[v.hex() for v in ids],
        root=root.hex(),
        paths=[dict(index=i, nodes=v) for i, v in nodes.items()],
    )


def transactions(boundary):
    ids = [bytes.fromhex(v) for v in boundary[0]["transactions"]]
    return [
        transaction_case("empty", [], []),
        transaction_case("singleton", ids[:1], [0]),
        transaction_case("slot199", ids, [0, 1]),
        transaction_case("reversed", ids[::-1], [0]),
        transaction_case(
            "widths",
            [i.to_bytes(32, "big") for i in range(513)],
            [0, 15, 16, 23, 24, 255, 256, 511, 512],
        ),
    ]


def generate(directory):
    boundary = json.loads(BOUNDARY.read_bytes())
    write(directory, "transactions.json", transactions(boundary))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=VECTORS)
    generate(parser.parse_args().out)
