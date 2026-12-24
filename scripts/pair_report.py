#!/usr/bin/env python3
"""Compare isolated and validated replays with independent block and epoch roots."""

import argparse
from collections import Counter, defaultdict
import csv
import gzip
import hashlib
from itertools import zip_longest
import json
from pathlib import Path
import re
from statistics import median

from pair_bench import MODES, REPEATS
from report import metrics, stats

ROOTS = {"Off": None, "Tx": "txRoot", "Stake": "stakeRoot", "Both": "root"}
CROSSINGS = [205372845, 205804807, 206236815]


def sha256(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def checked_times(path, reference, mode, integrated=False):
    times = []
    with path.open() as f:
        for ref, row in zip_longest(reference, csv.DictReader(f)):
            if not row or not ref or row["slot"] != ref["slot"]:
                raise ValueError(f"{path} missing or reordered block")
            expected = ref.get(ROOTS[mode], "")
            if row["root"] != expected:
                raise ValueError(f"{path} root mismatch at {ref['slot']}")
            if integrated:
                tx = ref["txRoot"] if mode in ("Both", "Tx") else ""
                stake = ref["stakeRoot"] if mode in ("Both", "Stake") else ""
                if (row["epoch"], row["txRoot"], row["stakeRoot"]) != (ref["epoch"], tx, stake):
                    raise ValueError(f"{path} subtree mismatch at {ref['slot']}")
            times.append(int(row["ns"]))
    return times


def read_ledger(path, reference):
    times, gc, sizes = [], [], []
    with path.open() as f:
        rows = csv.reader(f, delimiter="\t")
        header = [n.strip() for n in next(rows)]
        count = header.index("blockBytes") + 1
        for ref, row in zip_longest(reference, rows):
            if not ref or not row:
                raise ValueError(f"unexpected block count in {path}")
            entry = dict(zip(header, map(int, row)))
            if entry["slot"] != int(ref["slot"]) or int(row[count]) != int(ref["transactions"]):
                raise ValueError(f"{path} block mismatch at {ref['slot']}")
            times.append(entry["totalTime"])
            gc.append(entry["gc"])
            sizes.append(entry["blockBytes"])
    return times, gc, sizes


def isolated(src, reference):
    result = {}
    for mode in MODES:
        samples = []
        for i in range(REPEATS):
            prefix = f"{mode}{i}"
            times = checked_times(src / f"{prefix}.csv", reference, mode)
            run = metrics((src / f"{prefix}.log").read_text())
            samples.append(dict(loopNs=run["loop_ns"], initialNs=run["initial_ns"],
                                allocated=run["loop_allocated"], peakRss=run["peakRssBytes"],
                                blockNs=stats(times)))
        result[mode] = dict(medianLoopNs=median(r["loopNs"] for r in samples),
                            medianAllocated=median(r["allocated"] for r in samples),
                            medianRss=median(r["peakRss"] for r in samples), samples=samples)
    return result


def openings(src, reference, epochs):
    timings = {"pool": [[], [], []], "tx": [[], [], []]}
    pending = Counter()
    for row in reference:
        pending["tx", row["slot"]] = int(row["transactions"])
    starts = {}
    for row in reference:
        starts.setdefault(row["epoch"], row["slot"])
    for e, slot in starts.items():
        pending["pool", slot] = epochs[e]["pools"]
    with (src / "Proofs.csv").open() as f:
        seen = Counter()
        for row in csv.DictReader(f):
            key = row["kind"], row["slot"]
            if seen[key] != int(row["index"]) or seen[key] >= pending[key]:
                raise ValueError(f"unexpected proof {key}")
            seen[key] += 1
            for values, field in zip(timings[key[0]], ("bytes", "openNs", "verifyNs")):
                values.append(int(row[field]))
        if seen != pending:
            raise ValueError("missing proofs")
    return {k: dict(count=len(s), bytes=stats(s), openNs=stats(o), verifyNs=stats(v))
            for k, (s, o, v) in timings.items()}


def rollback(src):
    samples = defaultdict(list)
    with (src / "Rollback.csv").open() as f:
        for row in csv.DictReader(f):
            samples[int(row["slot"])].append(int(row["ns"]))
    if sorted(samples) != CROSSINGS or any(len(v) != 20 for v in samples.values()):
        raise ValueError("unexpected rollback window")
    return {slot: stats(values) for slot, values in samples.items()}


def process_metrics(log):
    data = metrics(log)
    mac = re.search(r"([\d.]+) user\s+([\d.]+) sys", log)
    if mac:
        data["cpuSeconds"] = round(sum(map(float, mac.groups())), 3)
    else:
        cpu = re.findall(r"(?:User|System) time \(seconds\): ([\d.]+)", log)
        if len(cpu) == 2:
            data["cpuSeconds"] = round(sum(map(float, cpu)), 3)
    return data


def validated(src, dest, reference):
    out = {}
    slots = [int(r["slot"]) for r in reference]
    counts = [int(r["transactions"]) for r in reference]
    columns = {"slot": slots, "transactions": counts}
    boundaries = [slots.index(s) for s in CROSSINGS]
    for mode in MODES:
        prefix = "pair-" + mode.lower()
        run = process_metrics((src / f"{prefix}.log").read_text())
        ledger, gc, sizes = read_ledger(src / f"{prefix}.csv", reference)
        if columns.setdefault("blockBytes", sizes) != sizes:
            raise ValueError("block sizes changed between runs")
        hook = [0]*len(slots)
        if mode != "Off":
            hook = checked_times(src / f"{prefix}.roots.csv", reference, mode, integrated=True)
            columns[mode + "Ns"] = hook
        columns[mode + "LedgerUs"] = ledger
        columns[mode + "GCUs"] = gc
        timed = [us*1000+ns for us, ns in zip(ledger, hook, strict=True)]
        out[mode] = dict(process=run, ledgerUs=stats(ledger), gcUs=sum(gc), hookNs=stats(hook),
                         ledgerAndHookNs=stats(timed),
                         boundaries=[dict(slot=slots[i], ledgerUs=ledger[i], hookNs=hook[i])
                                     for i in boundaries],
                         hookPctOfLedger=100*sum(hook)/(1000*sum(ledger)))
    with (dest / "timings.csv.gz").open("wb") as raw:
        with gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as f:
            f.write((",".join(columns) + "\n").encode())
            for row in zip(*columns.values(), strict=True):
                f.write((",".join(map(str, row)) + "\n").encode())
    return out


def report(src, dest, trace_only=False):
    with (src / "reference.csv").open() as f:
        reference = list(csv.DictReader(f))
    epochs = json.loads((src / "epochs.json").read_text())
    slots = [int(r["slot"]) for r in reference]
    txs = [int(r["transactions"]) for r in reference]
    if len(set(slots)) != 51770 or slots != sorted(set(slots)) or sum(txs) != 297109:
        raise ValueError("unexpected trace")
    result = dict(blocks=len(slots), first=slots[0], last=slots[-1], empty=txs.count(0),
                  transactions=sum(txs), maxTransactions=max(txs), epochs=epochs,
                  eventsSha256=sha256(src / "events.bin"), referenceSha256=sha256(src / "reference.csv"),
                  examples=[r for r in reference if int(r["slot"]) in [slots[0], *CROSSINGS, slots[-1]]],
                  retainedHeap=metrics((src / "Live.log").read_text()),
                  isolated=isolated(src, reference), proofs=openings(src, reference, epochs),
                  reapplyNs=rollback(src))
    check = src / "pair-check.roots.csv"
    if check.is_file():
        suffix = reference[-13535:]
        checked_times(check, suffix, "Both", integrated=True)
        read_ledger(src / "pair-check.csv", suffix)
        result["crossReleaseBlocks"] = len(suffix)
    dest.mkdir(parents=True, exist_ok=True)
    if not trace_only:
        result["validated"] = validated(src, dest, reference)
    (dest / "summary.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--trace-only", action="store_true")
    args = cli.parse_args()
    report(args.source, args.output, args.trace_only)
