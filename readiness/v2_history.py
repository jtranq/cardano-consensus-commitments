"""Reconstruct a historical v2 cross-check from archived weights and pool registrations."""

import argparse
from collections import defaultdict
import csv
import gzip
from hashlib import sha256
import json
from pathlib import Path
from struct import iter_unpack

import cbor2

from archive import FIRST, END, RECORD
from election import Distribution
import independent_v2 as other
from vectors import rows, u64

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "results/qualification"
BASE = ROOT / "results/readiness"
START = FIRST - 2


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read_weights(stream, epoch, reference):
    e, amount, count = RECORD.unpack(stream.read(RECORD.size))
    require((e, amount, count) == (epoch, int(reference["activeStake"]), int(reference["pools"])),
            "weight metadata")
    data = stream.read(36 * count)
    pairs = list(iter_unpack(">28sQ", data))
    require(len(pairs) == count and [k for k, _ in pairs] == sorted({k for k, _ in pairs})
            and sum(n for _, n in pairs) == amount, "weight rows")
    require(rows(4, [k + u64(n) for k, n in pairs], amount).hex() == reference["stakeRoot"],
            "archived weight root")
    return dict(pairs)


def activation(initial, events):
    """Fixture-specific key changes. Membership comes from the ledger weight archive."""
    known = set(initial)
    previous = (-1, -1)
    updates = defaultdict(dict)
    for slot, index, pool, vrf in events:
        require(type(slot) is int and type(index) is int and 0 <= index < 2**32
                and previous < (slot, index), "unordered registrations")
        previous = slot, index
        epoch = 208 + (slot - 4492800) // 432000
        require(START <= epoch < END, "registration outside corpus")
        key = other.width(bytes.fromhex(pool), 28)
        value = other.width(bytes.fromhex(vrf))
        # New registrations can enter mark immediately at the next boundary.
        # A replacement first waits for the pending parameters to become current.
        target = epoch + (3 if key in known else 2)
        known.add(key)
        if target > FIRST:
            updates[target][key] = value
    return updates


def issuer_stream(stream, table, count):
    order = sorted(table)
    digest = sha256()
    seen = set()
    data = stream.read(count * 2)
    require(len(data) == count * 2, "short issuer index")
    for (i,) in iter_unpack(">H", data):
        require(i < len(order), "issuer out of range")
        key = order[i]
        amount, vrf = table[key]
        require(amount > 0, "issuer with zero stake")
        digest.update(key + vrf)
        seen.add(i)
    return dict(issuerPools=len(seen), issuerSha256=digest.hexdigest())


def extra_keys(data):
    require(sha256(data).hexdigest() == other.STATE, "wrong state")
    end, _, _ = other._delegations(data, 251228680)
    pools = cbor2.loads(data[end:end + 2**20])
    return {k.hex(): v[4].hex() for k, v in pools.items() if v[8] == 0}


def reconstruct(inputs, weights, issuers, initial, reference, handoffs):
    keys = {k: v for k, (_, v) in initial.items()}
    for p, v in inputs["inactive"].items():
        k = other.width(bytes.fromhex(p), 28)
        require(k not in keys, "duplicate initial registration")
        keys[k] = other.width(bytes.fromhex(v))
    require(len(keys) == 2940, "incomplete registration map")
    updates = activation(keys, inputs["registrations"])
    result = []
    before = {}
    for e in range(FIRST, END):
        keys.update(updates[e])
        amounts = read_weights(weights, e, reference[e])
        require(amounts.keys() <= keys.keys(), f"missing VRF hash at epoch {e}")
        table = {k: (n, keys[k]) for k, n in amounts.items()}
        if e == FIRST:
            require(table == initial, "initial weights or keys")
        tree = other.Tree(table)
        ref = Distribution((k, n, v) for k, (n, v) in table.items())
        require(tree.root == ref.root, "distribution mismatch")
        for k in table:
            require(tree.prove(k, 0).hex() == ref.opening(k, 0), "pool proof mismatch")
        rotations = sorted(k.hex() for k in table.keys() & before.keys()
                           if table[k][1] != before[k][1])
        record = issuer_stream(issuers, table, int(reference[e]["blocks"]))
        record.update(epoch=e, current=tree.root.hex(), pools=len(table), rotations=rotations)
        result.append(record)
        before = table
    require(not weights.read(1) and not issuers.read(1), "trailing evidence")
    for a, b in zip(result, result[1:]):
        a["forecast"] = b["current"]
    # Epoch 670 is outside the retained weight archive. Use its independent snapshot.
    result[-1]["forecast"] = handoffs[END][0]
    for e, pair in handoffs.items():
        if e == END:
            continue
        row = result[e - FIRST]
        require([row["current"], row["forecast"]] == pair, f"handoff mismatch at {e}")
    return result


def history(state=None):
    inputs = json.loads((DATA / "registrations.json").read_bytes())
    if state:
        require(extra_keys(state.read_bytes()) == inputs["inactive"], "inactive registrations")
    initial = cbor2.loads(gzip.decompress((BASE / "v2/mainnet.cbor.gz").read_bytes()))["records"][640]
    initial = {k: (a, v) for k, (a, v) in initial.items()}
    handoffs = {r["epoch"]: r["proofs"]["roots"]
                for r in json.loads((DATA / "handoffs.json").read_bytes())}
    require(sorted(handoffs) == [647, 648, 649, *range(664, 671)], "missing handoffs")
    with (BASE / "0-on.csv").open() as stream:
        reference = {int(row["epoch"]): row for row in csv.DictReader(stream)}
    with gzip.open(BASE / "encoding/pools.bin.gz", "rb") as weights, \
            gzip.open(DATA / "issuers.bin.gz", "rb") as issuers:
        records = reconstruct(inputs, weights, issuers, initial, reference, handoffs)
    require(records == json.loads((DATA / "distributions.json").read_bytes()),
            "distribution or issuer transcript mismatch")
    return inputs, reference, records


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--state", type=Path, help="also check inactive registrations in epoch 639")
    args = cli.parse_args()
    inputs, reference, records = history(args.state)
    print(len(records), "distributions,", sum(r["pools"] for r in records), "pool openings,",
          sum(len(r["rotations"]) for r in records), "changes between consecutive active maps")
