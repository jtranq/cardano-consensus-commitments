"""Reopen copies of one previous-build ledger snapshot on both enabled nodes."""

import argparse
from datetime import datetime
from pathlib import Path
import re
import shutil
from statistics import median
from tempfile import TemporaryDirectory

from integrated import PLACEMENT, SIGNED, counters, digest, read, restore, write
from integrated_report import check_runs
from cluster import MAGIC, events, node, ports, wait_for
from long_sync import endpoint, h, read_cbor
from long_sync_report import verify
from measure import micros

ORDER = (("previous", "enabled"), ("enabled", "previous")) * 2
STAGES = (
    "StartedOpeningDB",
    "StartedOpeningLgrDB",
    "ReplayFromSnapshot",
    "OpenedLgrDB",
    "OpenedDB",
)


def snapshot_written(log):
    # The tip is queryable while the immutable store is still catching up.
    # Only the closing event carries the elapsed time for a completed write.
    return any(
        row["data"].get("kind") == "TookSnapshot"
        and type(row["data"].get("enclosedTime", {}).get("edge")) in (int, float)
        for row in events(log)
    )


def trace(log):
    stamps = {}
    for event in events(log):
        data = event["data"]
        kind = data.get("kind")
        if kind in ("InvalidSnapshot", "ReplayFromGenesis", "InvalidBlock"):
            raise ValueError("snapshot recovery failed")
        if kind in STAGES:
            if kind in stamps:
                raise ValueError("repeated restart stage")
            stamps[kind] = datetime.fromisoformat(event["at"])
            if kind == "ReplayFromSnapshot":
                match = re.search(r"blockPointHash = ([0-9a-f]{64})", data["tip"])
                if not match:
                    raise ValueError("missing snapshot hash")
                tip = match[1]
    if set(stamps) != set(STAGES):
        raise ValueError("incomplete restart trace")
    offsets = {k: micros(stamps[k], stamps[STAGES[0]]) for k in STAGES}
    return dict(snapshotTip=tip, clock=offsets)


def check(rows, chain, headers):
    check_runs(rows, ORDER)
    index = {h(raw).hex(): i for i, raw in enumerate(headers)}
    anchor = rows[0]["snapshotTip"]
    if anchor not in index or index[anchor] >= len(headers) - 1:
        raise ValueError("expected an ancestor of the retained tip")
    deltas = []
    for i, order in enumerate(ORDER):
        pair = {}
        for arm, row in zip(order, rows[2 * i : 2 * i + 2], strict=True):
            if (
                row["snapshotTip"] != anchor
                or row["tip"] != chain["tip"]
                or row["stakeRoot"] != chain["stakeRoot"]
            ):
                raise ValueError("different snapshot or recovered endpoint")
            values = [row["clock"][k] for k in STAGES]
            if (
                any(type(v) is not int for v in values)
                or values[0] != 0
                or values != sorted(values)
            ):
                raise ValueError("invalid restart clock")
            pair[arm] = values[-1]
        deltas.append((pair["enabled"] - pair["previous"]) / 1000)
    return dict(
        blocksAfterSnapshot=len(headers) - index[anchor] - 1,
        databaseOpenDeltaMs=deltas,
        medianMs=median(deltas),
    )


def run(work, binaries, cli):
    restore(work)
    root = work / "on"
    tip = h(read_cbor(SIGNED, "on")[-1]).hex()

    def open_node(arm, name):
        return node(
            binaries[arm],
            None,
            root,
            name,
            ports(1)[0],
            [],
            cpus=PLACEMENT["live"]["producer"],
            heap_mib=4096,
            startup_timeout=180,
            ipc=True,
        )

    # Keep the original database unchanged between reads. Each node may
    # write a newer snapshot on shutdown.
    with open_node("previous", "edge") as log:
        endpoint(cli, log, MAGIC, tip)
        wait_for(lambda: snapshot_written(log), 90, "completed ledger snapshot")
    rows = []
    for i, order in enumerate(ORDER):
        for arm in order:
            with TemporaryDirectory(dir=root) as temp:
                dest = Path(temp)
                shutil.copytree(root / "edge/db", dest / "db")
                before = counters()
                with open_node(arm, dest.name) as log:
                    stake = endpoint(cli, log, MAGIC, tip)
                after = counters()
                row = dict(
                    index=i,
                    arm=arm,
                    stakeRoot=stake,
                    tip=tip,
                    before=before,
                    after=after,
                    **trace(log),
                )
                print(i, arm, row["clock"], flush=True)
                rows.append(row)
    return rows


def audit(folder):
    data = read(folder / "restore.json")
    host = read(folder / "live/host.json")
    if data["binaries"] != {arm: host["binaries"][arm] for arm in ORDER[0]}:
        raise ValueError("recovery used different builds")
    result = check(
        data["runs"], verify(SIGNED)["chains"]["on"], read_cbor(SIGNED, "on")
    )
    if result != data["summary"]:
        raise ValueError("published snapshot timings differ from the observations")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--run", nargs=3, type=Path, metavar=("PREVIOUS", "ENABLED", "CLI")
    )
    args = parser.parse_args()
    if args.run:
        old, new, cli = (p.resolve() for p in args.run)
        binaries = dict(previous=old, enabled=new)
        with TemporaryDirectory() as work:
            rows = run(Path(work), binaries, cli)
        summary = check(rows, verify(SIGNED)["chains"]["on"], read_cbor(SIGNED, "on"))
        write(
            args.output / "restore.json",
            dict(
                binaries={k: digest(v) for k, v in binaries.items()},
                runs=rows,
                summary=summary,
            ),
        )
    print(audit(args.output))
