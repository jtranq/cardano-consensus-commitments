#!/usr/bin/env python3
"""Validate the paired replay trace and publish the data behind the comparison."""

import argparse
import csv
import gzip
import json
import math
from pathlib import Path
import re
import statistics

from verify import combine, digest, verify

CROSSING = 206236815
NETWORK = 764824073


def stats(values):
    v = sorted(values)
    return dict(mean=round(statistics.mean(v), 3), p50=statistics.median(v),
                p95=v[math.ceil(len(v)*.95)-1], p99=v[math.ceil(len(v)*.99)-1],
                max=v[-1], sum=sum(v))


def metrics(log):
    result = {}
    for key, value in re.findall(r"^(\w+)=([\d.]+)$", log, re.MULTILINE):
        result[key] = float(value) if "." in value else int(value)
    for name, pattern, scale in [
        ("peakRssBytes", r"(\d+)\s+maximum resident set size", 1),
        ("peakRssBytes", r"Maximum resident set size \(kbytes\):\s*(\d+)", 1024),
        ("peakFootprintBytes", r"(\d+)\s+peak memory footprint", 1),
        ("maxResidencyBytes", r"([\d,]+) bytes maximum residency", 1),
        ("allocatedBytes", r"([\d,]+) bytes allocated in the heap", 1),
    ]:
        match = re.search(pattern, log)
        if match:
            result[name] = int(match[1].replace(",", ""))*scale
    return result


def index_root(path):
    """Reconstruct the final commitment from just the exported 66-byte records."""
    leaves = [digest(8)] * (1 << 18)
    current = 0
    previous = b""
    records = bytearray()
    with path.open("rb") as f:
        while record := f.read(66):
            if len(record) != 66 or record[:34] <= previous:
                raise ValueError("invalid or unordered index record")
            previous = record[:34]
            prefix = int.from_bytes(record[:3], "big") >> 6
            if prefix != current:
                leaves[current] = digest(8, records)
                current = prefix
                records.clear()
            records.extend(record)
    leaves[current] = digest(8, records)
    while len(leaves) > 1:
        leaves = [digest(9, x, y) for x, y in zip(leaves[::2], leaves[1::2])]
    return leaves[0].hex()


def build_report(src, dest):
    dest.mkdir(exist_ok=True, parents=True)
    log = (src / "audit.log").read_text()
    report = {"process": metrics(log)}
    path = src / "audit.csv"
    with path.open() as f:
        reader = csv.reader(f, delimiter="\t")
        names = [x.strip() for x in next(reader)][:16] + ["txCount", "txBytes", "steps"]
        points = [dict(zip(names, map(int, row))) for row in reader]
    slots = [r["slot"] for r in points]
    if (len(slots) != 1024 or sorted(set(slots)) != slots or slots[0] != 206226644
            or slots[-1] != 206246905 or slots[512] != CROSSING
            or sum(r["txCount"] for r in points) != 4887):
        raise ValueError("unexpected replay range")
    report["workload"] = dict(blocks=len(points), transactions=4887,
                              blockBytes=sum(r["blockBytes"] for r in points),
                              firstSlot=slots[0], lastSlot=slots[-1], boundary=CROSSING)
    report["ledgerUs"] = stats([r["totalTime"] for r in points])
    report["gcUs"] = sum(r["gc"] for r in points)
    report["boundaryLedgerUs"] = points[512]["totalTime"]
    baseline = src / "baseline.csv"
    if baseline.exists():
        with baseline.open() as f:
            reader = csv.DictReader(f, delimiter="\t")
            other = list(reader)
        if [int(r["slot"]) for r in other] != slots:
            raise ValueError("baseline did not cover the same blocks")
        report["baseline"] = {
            "ledgerUs": stats([int(r["totalTime"]) for r in other]),
            "gcUs": sum(int(r["gc"]) for r in other),
            "process": metrics((src / "baseline.log").read_text()),
        }
        (dest / "baseline.csv.gz").write_bytes(gzip.compress(baseline.read_bytes(), mtime=0))
    side = src / "audit.roots.csv"
    with side.open() as f:
        trace = list(csv.DictReader(f))
    if [int(r["slot"]) for r in trace] != slots:
        raise ValueError("trace length or ordering mismatch")
    if [int(r["epoch"]) for r in trace] != [674]*512 + [675]*512:
        raise ValueError("unexpected epoch rotation")
    for column in ("ns", "txNs", "stakeNs", "utxoNs", "combineNs", "changes"):
        report[column] = stats([int(r[column]) for r in trace])
        report[column]["boundary"] = int(trace[512][column])
    report["relativeTimePct"] = round(report["ns"]["sum"] / (10*report["ledgerUs"]["sum"]), 3)
    stake = [r["stakeRoot"] for r in trace]
    if len(set(stake[:512])) != 1 or len(set(stake[512:])) != 1 or stake[0] == stake[-1]:
        raise ValueError("stake did not rotate exactly once")
    for r in trace:
        root = combine(NETWORK, int(r["slot"]), int(r["epoch"]), bytes.fromhex(r["txRoot"]),
                       bytes.fromhex(r["utxoRoot"]), bytes.fromhex(r["stakeRoot"]))
        if root.hex() != r["root"]:
            raise ValueError(f"root mismatch at slot {r['slot']}")
        if sum(int(r[c]) for c in ("txNs", "stakeNs", "utxoNs", "combineNs")) != int(r["ns"]):
            raise ValueError("inconsistent component times")
    plain = src / "combined.csv"
    if plain.exists():
        plain_roots = src / "combined.roots.csv"
        with plain.open() as f:
            data = list(csv.DictReader(f, delimiter="\t"))
        with plain_roots.open() as f:
            actual = list(csv.DictReader(f))
        if [int(r["slot"]) for r in data] != slots:
            raise ValueError("combined run block range mismatch")
        for k in ["slot", "epoch", "changes", "txRoot", "utxoRoot", "stakeRoot", "root"]:
            if [r[k] for r in actual] != [r[k] for r in trace]:
                raise ValueError(f"combined run mismatch in {k}")
        comparison = report["combined"] = {
            "ledgerUs": stats([int(r["totalTime"]) for r in data]),
            "gcUs": sum(int(r["gc"]) for r in data),
            "boundaryLedgerUs": int(data[512]["totalTime"]),
            "process": metrics((src / "combined.log").read_text()),
        }
        for column in ("ns", "txNs", "stakeNs", "utxoNs", "combineNs"):
            comparison[column] = stats([int(r[column]) for r in actual])
            comparison[column]["boundary"] = int(actual[512][column])
        comparison["relativeTimePct"] = round(comparison["ns"]["sum"] /
                                                 (10*comparison["ledgerUs"]["sum"]), 3)
        for file in (plain, plain_roots):
            (dest / (file.name+".gz")).write_bytes(gzip.compress(file.read_bytes(), mtime=0))
    if "full_rebuild_match=true" not in log:
        raise ValueError("missing rebuild check")
    size = (src / "index.bin").stat().st_size
    if size != 66 * report["process"]["final_entries"]:
        raise ValueError("wrong index size")
    if index_root(src / "index.bin") != trace[-1]["utxoRoot"]:
        raise ValueError("exported index differs from the replay root")
    report["indexBytes"] = size
    example = json.loads((src / "example.json").read_text())
    trusted = bytes.fromhex(trace[slots.index(example["slot"])]["root"])
    verify(example, trusted)
    for file in (path, side):
        (dest / (file.name+".gz")).write_bytes(gzip.compress(file.read_bytes(), mtime=0))
    report["proofs"] = {name: len(bytes.fromhex(example[name + "Proof"]))
                        for name in ("tx", "output", "stake")}
    for name, data in (("example", example), ("summary", report)):
        (dest / f"{name}.json").write_text(json.dumps(data, indent=2, sort_keys=True)+"\n")
    print("All roots matched. Final index and three inclusion proofs verified.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("runs", type=Path)
    cli.add_argument("destination", type=Path)
    args = cli.parse_args()
    build_report(args.runs, args.destination)
