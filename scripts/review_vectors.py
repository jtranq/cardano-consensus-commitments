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
    root = h(b"\x06" + u64(count) + u64(total) + b"".join(level))
    if root != rows(4, entries, total):
        raise ValueError("inconsistent pool tree")
    return dict(
        name=name,
        pools=dict(sorted(pools.items())),
        total=total,
        root=root.hex(),
        paths=[p.hex() for p in paths],
    )


def zero_stake_vectors():
    context = dict(network=20261224, slot=201, epoch=2)
    tx = trie([])

    def parent(stake):
        return combine(context["network"], context["slot"], context["epoch"], tx, stake).hex()

    cases = []
    for n in (0, 1, 3):
        tree = stake_case(f"zero{n}", {f"{i:056x}": 0 for i in reversed(range(n))})
        tree["parent"] = parent(bytes.fromhex(tree["root"]))
        cases.append(tree)

    # Give the impossible positive claim its own matching parent. A verifier
    # that only compares digests would incorrectly accept it.
    pool = bytes(28)
    invalid = []
    for n, amount in ((0, 0), (1, 1)):
        fields = u64(n) + u64(0)
        leaf = h(b"\x04" + u64(0) + pool + u64(amount))
        invalid.append(
            dict(
                root=parent(h(b"\x06" + fields + (leaf if n else b""))),
                claim=dict(index=0, poolId=pool.hex(), amount=amount, total=0),
                opening=(b"\x04" + fields + u64(0)).hex(),
            )
        )
    return dict(context=context, txRoot=tx.hex(), stakes=cases, invalid=invalid)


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


def invalid_cases(txs, pools, parents):
    import copy

    cases = []
    tx = dict(
        root=parents[0]["root"],
        context=parents[0]["context"],
        claim=dict(index=0, txId=txs[2]["ids"][0]),
        proof=dict(stakeRoot=pools[0]["root"], nodes=txs[2]["paths"][0]["nodes"]),
    )
    pool = dict(
        root=parents[1]["root"],
        context=parents[1]["context"],
        claim=dict(
            index=0,
            poolId=next(iter(pools[1]["pools"])),
            amount=pools[1]["total"],
            total=pools[1]["total"],
        ),
        proof=dict(txRoot=txs[0]["root"], opening=pools[1]["paths"][0]),
    )

    def case(base, name):
        entry = copy.deepcopy(base)
        cases.append(dict(reason=name, request=entry))
        return entry

    for field in ("network", "slot", "epoch"):
        case(tx, f"wrong {field}")["context"][field] += 1
    case(tx, "wrong parent")["root"] = "00" * 32
    case(tx, "other position")["claim"]["index"] = 1
    case(tx, "other transaction")["claim"]["txId"] = txs[2]["ids"][1]
    case(tx, "wrong stake root")["proof"]["stakeRoot"] = "ff" * 32
    case(tx, "missing leaf")["proof"]["nodes"].pop()
    case(tx, "extra leaf")["proof"]["nodes"].append(tx["proof"]["nodes"][-1])
    case(tx, "empty opening")["proof"]["nodes"] = []
    # Give malformed shapes their own matching parent so hash comparison alone cannot pass.
    for name, encoded in [
        ("nonminimal leaf tag", "8318024200005820" + tx["claim"]["txId"]),
        ("empty extension", "8301405820" + "00" * 32),
        ("one-child branch", "8200905820" + "00" * 32 + "f6" * 15),
    ]:
        item = case(tx, name)
        item["proof"]["nodes"] = [encoded]
        item["root"] = combine(
            20261224, 199, 1, h(bytes.fromhex(encoded)), bytes.fromhex(tx["proof"]["stakeRoot"])
        ).hex()
    case(pool, "other pool")["claim"]["poolId"] = "00" * 28
    case(pool, "different weight")["claim"]["amount"] -= 1
    case(pool, "different denominator")["claim"]["total"] += 1
    case(pool, "index outside tree")["claim"]["index"] = 1
    case(pool, "extra sibling")["proof"]["opening"] += "00" * 32
    case(pool, "truncated opening")["proof"]["opening"] = "04"
    case(pool, "wrong domain")["proof"]["opening"] = "01" + pool["proof"]["opening"][2:]
    return cases


def generate(directory):
    boundary = json.loads(BOUNDARY.read_bytes())
    txs, pools = transactions(boundary), stakes(boundary)
    write(directory, "transactions.json", txs)
    write(directory, "stakes.json", pools)
    parents = contexts(boundary, txs, pools)
    write(directory, "contexts.json", parents)
    write(directory, "invalid.json", invalid_cases(txs, pools, parents))
    write(
        directory,
        "transaction.json",
        dict(stakeRoot=pools[0]["root"], nodes=txs[2]["paths"][0]["nodes"]),
    )
    write(directory, "pool.json", dict(txRoot=txs[0]["root"], opening=pools[1]["paths"][0]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=VECTORS)
    parser.add_argument("--zero-stake", action="store_true")
    args = parser.parse_args()
    if args.zero_stake:
        write(args.out / "zero-stake", "candidate.json", zero_stake_vectors())
    else:
        generate(args.out)
