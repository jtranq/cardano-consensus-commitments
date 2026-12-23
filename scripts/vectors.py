#!/usr/bin/env python3
"""Generate a small deterministic cross-language test vector."""

from verify import combine, digest, u64


def rows(t, values, total=0):
    level = [digest(t, u64(i), x) for i, x in enumerate(values)]
    while len(level) > 1:
        level = [digest(t+1, *level[i:i+2]) if i+1 < len(level) else level[i]
                 for i in range(0, len(level), 2)]
    return digest(t+2, u64(len(values)), u64(total), *level)


def index(pairs):
    buckets = {}
    for key, val in sorted(pairs):
        k = int.from_bytes(key[:3], "big") >> 6
        buckets[k] = buckets.get(k, b"") + key + digest(7, val)
    nodes = {k: digest(8, val) for k, val in buckets.items()}
    empty = digest(8)
    for _ in range(18):
        nodes = {k // 2: digest(9, nodes.get(k & ~1, empty), nodes.get(k | 1, empty))
                 for k in nodes}
        empty = digest(9, empty, empty)
    return nodes.get(0, empty)


if __name__ == "__main__":
    ids = [bytes([i])*32 for i in range(1, 6)]
    ledger = index([(ids[0]+b"\0\0", b"a"), (ids[0]+b"\0\1", b"b"),
                    (b"\xff"*34, b"c")])
    tx = rows(1, ids)
    stake = rows(4, [ids[0][:28]+u64(20), ids[1][:28]+u64(30)], 50)
    root = combine(764824073, 206236815, 675, tx, ledger, stake)
    print(root.hex())
