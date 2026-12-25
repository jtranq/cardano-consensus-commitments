"""Account for the private nodes' databases after shutdown, including trailing blocks."""

import argparse
from collections import Counter
from pathlib import Path
from hashlib import sha256

from network_report import load, ROLES
from testnet import CONTROL, MAGIC, MODES, header_fields, read, write
from measure import blocks, distribution, u64


def inventory(db, epoch_length):
    sizes = Counter()
    for f in db.rglob("*"):
        if f.is_file():
            sizes[f.relative_to(db).parts[0]] += f.stat().st_size
    snapshots = []
    for folder in sorted((db / "ledger").iterdir()):
        if folder.name.isdecimal() and folder.is_dir():
            slot = int(folder.name)
            snapshots.append(
                dict(
                    slot=slot,
                    epoch=slot // epoch_length,
                    stateBytes=(folder / "state").stat().st_size,
                    tableBytes=(folder / "tables").stat().st_size,
                )
            )
    return dict(bytes=dict(sorted(sizes.items())), snapshots=snapshots)


def chain(root, samples, magic, length):
    snapshots = read(root / "snapshots.json")
    stakes = {int(e): distribution(s) for e, s in snapshots.items()}
    header_hashes = {}
    tips = {}
    root_digest = sha256()
    tx_digest = sha256()
    for role in ROLES:
        stored = sorted(blocks(root / role / "db"), key=lambda b: b[1][0])
        if len(stored) < len(samples):
            raise ValueError(f"short chain on {role}")
        parent = None
        digest = sha256()
        for row, (key, body, raw, ids) in zip(samples, stored):
            height, slot, previous = body[:3]
            epoch = slot // length
            if previous != parent or (height, slot, epoch, len(ids), len(raw), body[6]) != tuple(
                int(row[k]) for k in ("height", "slot", "epoch", "txs", "headerBytes", "bodyBytes")
            ):
                raise ValueError("unexpected block or measured size")
            expected = header_fields(magic, slot, epoch, ids, stakes[epoch])
            if body[10:] != expected:
                raise ValueError("invalid commitment in retained block")
            parent = bytes.fromhex(key)
            digest.update(parent)
            if role == "producer":
                tx_digest.update(b"".join(ids))
            if role == "producer" and expected:
                root_digest.update(u64(slot) + expected[0])
        header_hashes[role] = digest.hexdigest()
        tips[role] = parent.hex()
    if len(set(header_hashes.values())) != 1:
        raise ValueError("nodes have different measured chains")
    tip_hash, tip_header, *_ = stored[-1]
    tip_epoch = tip_header[1] // length
    return dict(
        frozenTip=tip_hash,
        frozenBlocks=tip_header[0] + 1,
        frozenStakeRoot=stakes[tip_epoch].hex() if tip_epoch in stakes else None,
        measuredBlocks=len(samples),
        tip=tips["edge"],
        headerSequenceSha256=header_hashes["edge"],
        txSequenceSha256=tx_digest.hexdigest(),
        commitmentSequenceSha256=root_digest.hexdigest() if magic != CONTROL else None,
        stakeRoots={e: v.hex() for e, v in stakes.items()},
        activeStake={e: s["total"]["stakeSet"] for e, s in snapshots.items()},
    )


def audit(work, output, rounds, isolate=False):
    rows = []
    checked = []
    for i in range(rounds):
        for magic in MODES if isolate else (MAGIC, CONTROL):
            mode = MODES[magic]
            root = work / f"{i}-{magic}"
            length = read(root / "shelley-genesis.json")["epochLength"]
            samples = load(output / f"{i}-{mode}-samples.csv")
            checked.append(dict(trial=i, mode=mode, **chain(root, samples, magic, length)))
            for row in load(output / f"{i}-{mode}-resources.csv"):
                db = root / row["role"] / "db"
                data = inventory(db, length)
                if sum(data["bytes"].values()) != int(row["dbBytes"]) or set(
                    row["dbEntries"].split()
                ) != {p.name for p in db.iterdir()}:
                    raise ValueError("database changed since shutdown")
                rows.append(dict(trial=i, mode=mode, role=row["role"], **data))
    for role in ROLES:
        families = {tuple(row["bytes"]) for row in rows if row["role"] == role}
        if len(families) != 1:
            raise ValueError(f"database file groups differ for {role}")
    write(output / "database.json", rows)
    write(output / "chains.json", checked)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("work", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--rounds", type=int, default=2)
    cli.add_argument("--isolate", action="store_true")
    args = cli.parse_args()
    audit(args.work, args.output, args.rounds, args.isolate)
