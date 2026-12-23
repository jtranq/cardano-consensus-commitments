#!/usr/bin/env python3
"""Compare v0 UTxO indexes on the exact net changes from the audited window."""

import argparse
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
import platform
import statistics
import struct
import subprocess

from report import metrics, stats

ROOT = Path(__file__).resolve().parents[1]
MODES = ("reference", "packed", "direct", "buffered")
TRACE = "6a750c3f3e59ea4af2e1e9619654f8a2685ecd9669baf10b5fc2a623d1ec1e5e"
PASSES = 5


def run(build, work, out):
    timer = ["/usr/bin/time", "-l" if platform.system() == "Darwin" else "-v"]
    for mode in MODES:
        binary = build / ("index-reference" if mode == "reference" else "index-cardano-ledger")
        args = [binary, work / "db/ledger/205977556/tables", out / "deltas.bin", out / f"{mode}.csv"]
        if mode in ("direct", "buffered"):
            args.extend([out, mode])
        print(f"Measuring {mode}", flush=True)
        with (out / f"{mode}.log").open("w") as log:
            subprocess.run(timer + args + ["+RTS", "-T", "-s", "-A32m", "-RTS"],
                           stdout=log, stderr=subprocess.STDOUT, check=True)


def workload(path, audit):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != TRACE:
        raise ValueError("Unexpected trace. Check the snapshot, replay range and release pin.")
    offset = 6
    blocks = changes = buckets = deletes = 0
    distinct = set()
    while offset < len(data):
        slot, n = struct.unpack_from(">QI", data, offset)
        offset += 12
        touched = set()
        for _ in range(n):
            key, length = struct.unpack_from(">34sI", data, offset)
            offset += 38 + length
            if slot > 206226640:
                deletes += length == 0
                touched.add(int.from_bytes(key[:3], "big") >> 6)
        if slot > 206226640:
            if (slot, n) != (int(audit[blocks]["slot"]), int(audit[blocks]["changes"])):
                raise ValueError(f"Wrong trace at slot {slot}")
            blocks += 1
            changes += n
            buckets += len(touched)
            distinct.update(touched)
    if blocks != len(audit):
        raise ValueError("Incomplete trace")
    return dict(traceSha256=TRACE, traceBytes=len(data), blocks=blocks, changes=changes,
                deletes=deletes, bucketUpdates=buckets, distinctBuckets=len(distinct))


def compare(src, mode, audit, columns):
    log = (src / f"{mode}.log").read_text()
    initial = json.loads((ROOT / "results/index.json").read_text())
    if f'root={initial["root"]}\n' not in log or f'entries={initial["entries"]}\n' not in log:
        raise ValueError(f"{mode} snapshot mismatch")
    values = metrics(log)
    info = {k: values[k] for k in ("live_bytes", "window_live_bytes", "held_bytes",
                                    "peakRssBytes", "peakFootprintBytes") if k in values}

    def series(name):
        return [int(line.split("=")[1]) for line in log.splitlines() if line.startswith(name + "=")]

    allocations = series("allocated_bytes")
    finishes = [0] * PASSES if mode == "reference" else series("finish_ns")
    if len(allocations) != PASSES or len(finishes) != PASSES:
        raise ValueError(f"{mode} missing pass statistics")
    files = series("file_bytes")
    if mode in ("direct", "buffered"):
        if len(files) != PASSES + 2:
            raise ValueError(f"{mode} missing file sizes")
        info.update(initialFileBytes=files[0], warmFileBytes=files[1],
                    appendedBytes=[b-a for a, b in zip(files[1:], files[2:])])
    with (src / f"{mode}.csv").open() as f:
        rows = list(csv.DictReader(f))
    if len(rows) != len(audit) * PASSES:
        raise ValueError(f"{mode} incomplete sample")
    passes = []
    for i in range(PASSES):
        sample = rows[i*len(audit):(i+1)*len(audit)]
        for row, expected in zip(sample, audit):
            if (row["pass"], row["slot"], row["utxoRoot"]) != (
                    str(i+1), expected["slot"], expected["utxoRoot"]):
                raise ValueError(f"{mode} mismatch on pass {i+1} at {expected['slot']}")
        ns = [int(r["ns"]) for r in sample]
        columns[f"{mode}{i+1}"] = ns
        passes.append(dict(updateNs=stats(ns), finishNs=finishes[i],
                           totalNs=sum(ns)+finishes[i], allocatedBytes=allocations[i]))
    info.update(passes=passes, medianTotalNs=statistics.median(p["totalNs"] for p in passes),
                medianAllocatedBytes=statistics.median(allocations))
    return info


def combined(src, dest, audit):
    with (src / "combined.roots.csv").open() as f:
        rows = list(csv.DictReader(f))
    fields = ("slot", "epoch", "changes", "txRoot", "stakeRoot", "utxoRoot", "root")
    if len(rows) != len(audit) or any(a[k] != b[k] for a, b in zip(rows, audit) for k in fields):
        raise ValueError("Combined replay differs from the audited roots")
    with (src / "combined.csv").open() as f:
        ledger = list(csv.DictReader(f, delimiter="\t"))
    if [r["slot"] for r in ledger] != [r["slot"] for r in rows]:
        raise ValueError("Combined ledger slot mismatch")
    for name in ("combined.csv", "combined.roots.csv"):
        (dest / (name + ".gz")).write_bytes(gzip.compress((src / name).read_bytes(), mtime=0))
    return dict(ledgerUs=stats([int(r["totalTime"]) for r in ledger]),
                hookNs=stats([int(r["ns"]) for r in rows]),
                utxoNs=stats([int(r["utxoNs"]) for r in rows]),
                process=metrics((src / "combined.log").read_text()))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("build", type=Path, help="build.sh updates directory")
    cli.add_argument("work", type=Path, help="fixture directory")
    cli.add_argument("runs", type=Path, help="directory containing deltas.bin")
    cli.add_argument("--report-only", action="store_true")
    cli.add_argument("--combined", type=Path, help="include a separate combined replay")
    cli.add_argument("--output", type=Path)
    args = cli.parse_args()
    with gzip.open(ROOT / "results/audit.roots.csv.gz", "rt") as f:
        audit = list(csv.DictReader(f))
    result = {"workload": workload(args.runs / "deltas.bin", audit)}
    if not args.report_only:
        run(args.build, args.work, args.runs)
    dest = args.output or args.runs / "report"
    dest.mkdir(parents=True, exist_ok=True)
    columns = {"slot": [r["slot"] for r in audit]}
    for mode in MODES:
        info = compare(args.runs, mode, audit, columns)
        result[mode] = info
        print(f'{mode} verified {len(audit)*PASSES} roots, median {info["medianTotalNs"]/1e6:.2f} ms')
    if args.combined:
        result["combined"] = combined(args.combined, dest, audit)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(columns)
    writer.writerows(zip(*columns.values()))
    (dest / "timings-ns.csv.gz").write_bytes(gzip.compress(buf.getvalue().encode(), mtime=0))
    (dest / "summary.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
