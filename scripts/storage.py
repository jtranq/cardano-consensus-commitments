#!/usr/bin/env python3
"""Verify the persistent index, disabled control and restart against the pinned fixture."""

import argparse
import csv
import gzip
import json
from pathlib import Path

from report import NETWORK, metrics, stats
from updates import ROOT
from verify import combine

POINT_FIELDS = ("slot", "epoch", "changes", "root", "txRoot", "stakeRoot", "utxoRoot")


def check_rows(actual, expected, fields):
    if len(actual) != len(expected):
        raise ValueError("different block counts")
    for row, ref in zip(actual, expected):
        for key in fields:
            if row[key] != ref[key]:
                raise ValueError(f"{key} differs at {ref['slot']}")


def checkpoints(log):
    result = []
    for line in log.splitlines():
        if line.startswith("checkpoint,"):
            _, slot, block, root, count, pending, writes, active, retained, peak, rotated, ns = line.split(",")
            if rotated not in ("True", "False"):
                raise ValueError("unknown rotation flag")
            result.append(dict(slot=int(slot), block=block, root=root, blocks=int(count),
                               pendingBytes=int(pending), appendedBytes=int(writes),
                               activeBytes=int(active), retainedBytes=int(retained),
                               peakBytes=int(peak), compacted=rotated == "True", ns=int(ns)))
    return result


def check_points(points, rows):
    if not points:
        raise ValueError("no checkpoints")
    offset = 0
    for pt in points:
        n = pt["blocks"]
        if n < 1 or n > 1024 or offset+n > len(rows):
            raise ValueError("bad checkpoint interval")
        row = rows[offset+n-1]
        if int(row["slot"]) != pt["slot"] or row["utxoRoot"] != pt["root"]:
            raise ValueError("checkpoint root or slot mismatch")
        offset += n
        if n < 1024 and pt["pendingBytes"] < 32*1024**2 and offset < len(rows):
            raise ValueError("premature checkpoint")
    if offset != len(rows):
        raise ValueError("missing final checkpoint")


def analyze(src, dest, mode, recovery):
    def read(name, delim=","):
        with (src / name).open() as f:
            return list(csv.DictReader(f, delimiter=delim))

    def timing(mode):
        rows = read(mode + ".csv", "\t")
        log = (src / (mode + ".log")).read_text()
        return rows, dict(ledgerUs=stats([int(r["totalTime"]) for r in rows]),
                          process=metrics(log)), checkpoints(log)

    rows = read(mode + ".roots.csv")
    reference = read("reference-roots.csv")
    control, baseline, _ = timing("control")
    ledger, persistent, points = timing(mode)
    resumed, restart, resumed_points = timing(recovery)
    suffix = read(recovery + ".roots.csv")
    if len(rows) != 13535 or rows[0]["slot"] != "205977601" or rows[-1]["slot"] != "206246905":
        raise ValueError("wrong fixture")
    check_rows(rows, reference, ("slot", "changes", "utxoRoot"))
    check_rows(ledger, rows, ("slot",))
    check_rows(control, ledger, ("slot", "blockBytes"))
    with gzip.open(ROOT / "results/audit.roots.csv.gz", "rt") as f:
        audit = list(csv.DictReader(f))
    check_rows(rows[-len(audit):], audit, POINT_FIELDS)
    for row in rows:
        root = combine(NETWORK, int(row["slot"]), int(row["epoch"]),
                       *(bytes.fromhex(row[k]) for k in ("txRoot", "utxoRoot", "stakeRoot")))
        if root.hex() != row["root"]:
            raise ValueError("wrong combined commitment")
    index = json.loads((ROOT / "results/index.json").read_text())
    if (not points or points[0]["slot"] != 205977556 or points[0]["root"] != index["root"]
            or points[0]["blocks"] != 0):
        raise ValueError("starting checkpoint mismatch")
    check_points(points[1:], rows)
    if not any(p["compacted"] for p in points):
        raise ValueError("no compaction exercised")
    check_points(resumed_points, suffix)
    check_rows(suffix, rows[-points[-1]["blocks"]:], POINT_FIELDS)
    check_rows(resumed, suffix, ("slot",))
    if (resumed_points[-1]["block"] != points[-1]["block"]
            or "recovery_ns" not in restart["process"] or "initial_index_ns" in restart["process"]):
        raise ValueError("restart did not recover the expected point")
    costs = [int(r["ns"]) for r in rows]
    if any(int(row["ns"]) != sum(int(row[k]) for k in ("utxoNs", "txNs", "stakeNs", "combineNs"))
           for row in rows):
        raise ValueError("inconsistent component timing")
    if persistent["process"]["final_entries"] != restart["process"]["final_entries"]:
        raise ValueError("different live output counts after restart")
    for field in ("ns", "utxoNs"):
        persistent[field] = stats([int(r[field]) for r in rows])
    # The hook flushes on the threshold block. A short trailing interval
    # is flushed separately on shutdown and is outside the last block timer.
    trailing = points[-1]["blocks"] < 1024 and points[-1]["pendingBytes"] < 32*1024**2
    extra = points[-1]["ns"] if trailing else 0
    persisted = {p["slot"] for p in points[1:] if p["slot"] != points[-1]["slot"] or not trailing}
    persistent.update(
        hookWithFinalFlushNs=sum(costs)+extra,
        ordinaryHookNs=stats([ns for r, ns in zip(rows, costs) if int(r["slot"]) not in persisted]),
        normalCheckpointNs=stats([p["ns"] for p in points[1:] if not p["compacted"]]),
        compactionCheckpointNs=stats([p["ns"] for p in points[1:] if p["compacted"]]),
        appendedBytes=sum(p["appendedBytes"] for p in points[1:]),
        compactedBytes=sum(p["activeBytes"] for p in points[1:] if p["compacted"]),
        manifestBytes=(len(points)-1)*(93+12*262144+32),
        peakBytes=max(p["peakBytes"] for p in points), checkpoints=points)
    persistent["bytesWrittenAfterSeed"] = sum(persistent[k] for k in (
        "appendedBytes", "compactedBytes", "manifestBytes"))
    restart.update(blocks=len(suffix), startSlot=points[-2]["slot"], checkpoints=resumed_points)
    result = dict(blocks=len(rows), changes=sum(int(r["changes"]) for r in rows),
                  control=baseline, persistent=persistent, restart=restart)
    dest.mkdir(parents=True, exist_ok=True)
    for file in ("control.csv", mode+".csv", mode+".roots.csv", recovery+".csv", recovery+".roots.csv"):
        (dest / (file + ".gz")).write_bytes(gzip.compress((src / file).read_bytes(), mtime=0))
    print(f"{mode} matched {len(rows)} UTxO roots, {len(audit)} audited blocks and {len(suffix)} restarted blocks")
    return result


def summarize(src, dest):
    original = analyze(src, dest, "persistent", "resume")
    gradual = analyze(src, dest, "incremental", "restart")
    with (src / "persistent.roots.csv").open() as a, (src / "incremental.roots.csv").open() as b:
        check_rows(list(csv.DictReader(a)), list(csv.DictReader(b)), POINT_FIELDS)
    if [(p["block"], p["root"]) for p in original["persistent"]["checkpoints"]] != [
            (p["block"], p["root"]) for p in gradual["persistent"]["checkpoints"]]:
        raise ValueError("compaction strategies did not checkpoint the same blocks")
    # The first synchronous rotation marks the same budget crossing where
    # the incremental run schedules its first copy. Compare these same 512
    # blocks so an overall p95 cannot hide the cost during the copy.
    trigger = next(p["slot"] for p in original["persistent"]["checkpoints"] if p["compacted"])
    for data, name in ((original, "persistent"), (gradual, "incremental")):
        with (src / (name + ".roots.csv")).open() as f:
            window = [r for r in csv.DictReader(f) if int(r["slot"]) > trigger][:512]
        if len(window) != 512:
            raise ValueError("incomplete copy window")
        data["persistent"]["copyWindow"] = dict(firstSlot=int(window[0]["slot"]),
            lastSlot=int(window[-1]["slot"]), hookNs=stats([int(r["ns"]) for r in window]))
    result = dict(blocks=original["blocks"], changes=original["changes"], control=original["control"],
                  persistent=original["persistent"], resume=original["restart"],
                  incremental=gradual["persistent"], restart=gradual["restart"])
    (dest / "summary.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("runs", type=Path)
    cli.add_argument("--output", type=Path)
    args = cli.parse_args()
    summarize(args.runs, args.output or args.runs / "report")
