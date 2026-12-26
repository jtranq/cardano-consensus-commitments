"""Rebuild the small v1 conformance corpus from public data."""

import argparse
import json
from pathlib import Path

import cbor2

from pair_input import combine, h, nibbles, trie
from vectors import rows, u64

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


def stake_case(name, pools):
    entries = [bytes.fromhex(k) + u64(v) for k, v in sorted(pools.items())]
    total = sum(pools.values())
    count = len(entries)
    level = [h(b"\x04" + u64(i) + row) for i, row in enumerate(entries)]
    paths = [b"\x04" + u64(count) + u64(total) + u64(i) for i in range(count)]
    depth = 0
    while len(level) > 1:
        for i in range(count):
            sibling = (i >> depth) ^ 1
            if sibling < len(level):
                paths[i] += level[sibling]
        level = [
            h(b"\x05" + level[i] + level[i + 1]) if i + 1 < len(level) else level[i]
            for i in range(0, len(level), 2)
        ]
        depth += 1
    root = h(b"\x06" + u64(count) + u64(total) + level[0])
    if root != rows(4, entries, total):
        raise ValueError("inconsistent pool tree")
    return dict(
        name=name,
        pools=dict(sorted(pools.items())),
        total=total,
        root=root.hex(),
        paths=[p.hex() for p in paths],
    )


def stakes(boundary):
    cases = []
    for item, slot in zip(boundary, (199, 201), strict=True):
        weights = {k: v["stakeSet"] for k, v in item["snapshot"]["pools"].items()}
        cases.append(stake_case(f"slot{slot}", weights))
    for n in (2, 3, 5):
        cases.append(
            stake_case(f"size{n}", {f"{i:056x}": i * 1000000 for i in reversed(range(n))})
        )
    return cases


def contexts(boundary, txs, pools):
    result = []
    for i, (t, p) in enumerate(((2, 0), (0, 1), (4, 4), (1, 2), (3, 3))):
        slot = (199, 201, 250, 251, 252)[i]
        context = dict(network=20261224, slot=slot, epoch=slot // 100)
        root = combine(
            context["network"],
            slot,
            context["epoch"],
            bytes.fromhex(txs[t]["root"]),
            bytes.fromhex(pools[p]["root"]),
        )
        if i < 2:
            body, _ = cbor2.loads(bytes.fromhex(boundary[i]["header"]))
            if body[1] != slot or body[10] != root:
                raise ValueError("wrong signed header commitment")
        result.append(
            dict(
                context=context,
                transactions=txs[t]["name"],
                stake=pools[p]["name"],
                root=root.hex(),
            )
        )
    return result


def generate(directory):
    boundary = json.loads(BOUNDARY.read_bytes())
    txs, pools = transactions(boundary), stakes(boundary)
    write(directory, "transactions.json", txs)
    write(directory, "stakes.json", pools)
    write(directory, "contexts.json", contexts(boundary, txs, pools))
    write(
        directory,
        "transaction.json",
        dict(stakeRoot=pools[0]["root"], nodes=txs[2]["paths"][0]["nodes"]),
    )
    write(directory, "pool.json", dict(txRoot=txs[0]["root"], opening=pools[1]["paths"][0]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=VECTORS)
    generate(parser.parse_args().out)
