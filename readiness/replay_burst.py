"""Inspect three adjacent slot ranges around a memory increase in epoch 659."""

import argparse
from hashlib import sha256
from pathlib import Path

import cbor2

from archive import CHUNK, INDEX, RECORD, blocks
from long_sync import encode, read_cbor
from qualification_replay import ARMS, CLOCK, ROUNDS
from replay_memory import BASE, TUNED

# Zero-based position in the 30-epoch sequence. The digest covers the
# independent archive's (slot, epoch, transaction count) tuples in this slice.
OFFSET = 418493
DIGEST = "63f7a7c11f2c2bd05b4940c26bccfd54b6b7e5515c091ff6b57e7546809e4fcf"
START = 199629000
WIDTH = 3000
SIZE = 433
COLUMNS = ("slot", "totalTime", "majGcCount", "allocatedBytes")


def extract(path):
    with path.open("rb") as f:
        header = f.readline().decode().rstrip().split("\t")
        indices = [header.index(k) for k in COLUMNS] + [header.index("blockBytes") + 1]
        rows = []
        for line in f:
            slot = int(line.partition(b"\t")[0])
            if slot < START:
                continue
            if slot >= START + 3 * WIDTH:
                break
            fields = line.split(b"\t")
            rows.append([int(fields[i]) for i in indices])
        return rows


def window(rows, clocks):
    if len(rows) != SIZE:
        raise ValueError("incomplete allocation window")
    digest = sha256()
    stats = [
        dict(blocks=0, transactions=0, allocatedBytes=0, major=0) for _ in range(3)
    ]
    for i, (slot, elapsed, major, allocated, count) in enumerate(rows, OFFSET):
        if (
            not START <= slot < START + 3 * WIDTH
            or elapsed != CLOCK.unpack_from(clocks, i * CLOCK.size)[0]
            or min(major, allocated, count) < 0
        ):
            raise ValueError("different ledger sample")
        digest.update(RECORD.pack(slot, 659, count))
        r = stats[(slot - START) // WIDTH]
        r["blocks"] += 1
        r["transactions"] += count
        r["allocatedBytes"] += allocated
        r["major"] += major
    if digest.hexdigest() != DIGEST:
        raise ValueError("different slot or transaction count")
    return stats


def traffic(immutable):
    counts = []
    for number in range(START // CHUNK, (START + 3 * WIDTH - 1) // CHUNK + 1):
        data = (immutable / f"{number:05}.chunk").read_bytes()
        index = (immutable / f"{number:05}.secondary").read_bytes()
        for (_, _, ids, size), (offset, *_, slot) in zip(
            blocks(data, index, number), INDEX.iter_unpack(index), strict=True
        ):
            if START <= slot < START + 3 * WIDTH:
                _, (_, txs, witnesses, _, _) = cbor2.loads(data[offset : offset + size])
                if len(txs) != len(witnesses) or len(txs) != len(ids):
                    raise ValueError("mismatched Conway bodies and witnesses")
                inputs = sum(len(tx[0]) for tx in txs)
                redeemers = sum(len(w.get(5, ())) for w in witnesses)
                counts.append([slot, len(txs), inputs, redeemers])
    return counts


def workload(counts):
    digest = sha256()
    stats = [dict(inputs=0, redeemers=0) for _ in range(3)]
    for slot, txs, inputs, redeemers in counts:
        if min(inputs, redeemers) < 0 or not START <= slot < START + 3 * WIDTH:
            raise ValueError("bad block counts")
        digest.update(RECORD.pack(slot, 659, txs))
        row = stats[(slot - START) // WIDTH]
        row["inputs"] += inputs
        row["redeemers"] += redeemers
    if digest.hexdigest() != DIGEST:
        raise ValueError("unexpected workload")
    return stats


def inspect(folder, raw=None, immutable=None):
    paths = {
        f"{i}-{ARMS[a]}": folder.parent / "qualification/replay"
        for i, order in enumerate(ROUNDS)
        for a in order
    }
    paths.update({name: folder / "standard" for name, _, _ in BASE})
    paths.update({name: folder / "lower" for name, _, _ in TUNED})
    if raw:
        slices = {name: extract(raw / (name + ".csv")) for name in paths}
        counts = traffic(immutable)
    else:
        data = read_cbor(folder, "burst")
        slices, counts = data["samples"], data["traffic"]
        if immutable and traffic(immutable) != counts:
            raise ValueError("different input or redeemer counts")
    profile = workload(counts)
    if slices.keys() != paths.keys():
        raise ValueError("missing or extra processes")
    results = {
        name: window(slices[name], read_cbor(path, name)["clocks"])
        for name, path in paths.items()
    }
    if raw:
        encode(folder / "burst.cbor.gz", dict(samples=slices, traffic=counts))
    return results, profile


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument("--extract", type=Path, metavar="RAW_CSV_DIRECTORY")
    cli.add_argument(
        "--immutable", type=Path, help="recount transaction inputs and redeemers"
    )
    args = cli.parse_args()
    if args.extract and not args.immutable:
        cli.error("provide --immutable with --extract")
    results, profile = inspect(args.folder, args.extract, args.immutable)
    for name, rows in results.items():
        print(
            name,
            "allocated GiB",
            *(round(r["allocatedBytes"] / 2**30, 3) for r in rows),
        )
    for row, counts in zip(results["upstream"], profile, strict=True):
        print(row["blocks"], "blocks", row["transactions"], "transactions", counts)
