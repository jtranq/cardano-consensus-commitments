"""Export per-block Linux pilot timings and check them against the paired report."""

import argparse
from array import array
import csv
from gzip import GzipFile, open as gzip_open
from io import TextIOWrapper
import json
from pathlib import Path
from math import comb
from statistics import median
import struct

from pilot import (
    ENCODER_ORDER,
    ORDER,
    REFERENCE,
    ROOT,
    check_cgroup,
    compare_reference,
    digest,
    window,
)
from readiness_report import SAMPLE, compare, percentile


def header(order):
    return ["epoch", "slot", "transactions"] + [
        f"{name}_{field}" for name in order for field in ("ledgerUs", "hookNs")
    ]


HEADER = header(ORDER)


def run_order(state):
    order = ENCODER_ORDER if state.get("encoder") else ORDER
    if state["verified"] is not True or tuple(state["order"]) != order:
        raise ValueError("incomplete pilot or unexpected order")
    if state["referenceSha256"] != digest(REFERENCE) or state["inputsSha256"] != digest(
        ROOT / "readiness/inputs.sha256"
    ):
        raise ValueError("unexpected reference or input manifest")
    return order


def upper_median(values):
    """Exact one-sided sign bound. A short series may have no finite bound."""
    n = len(values)
    covered = 0
    for i, value in enumerate(sorted(values)):
        covered += comb(n, i)
        if 100 * covered >= 95 * 2**n:
            return dict(upper=value, coverage=covered / 2**n, rank=i + 1)
    return dict(upper=None, coverage=None, rank=None)


def effects(runs):
    limits = {"replayPercent": 1, "peakRssPercent": 2, "validationP99DeltaMs": 1}
    metrics = {}
    for field, limit in limits.items():
        values = [run["delta"][field] for run in runs]
        metrics[field] = dict(
            median=median(values) if values else None,
            limit=limit,
            misses=sum(x >= limit for x in values),
            **upper_median(values),
        )
    return metrics


def encoder_summary(state, summary):
    runs = summary["runs"]
    clean = [
        i
        for i in range(len(runs))
        if not any(
            state["samples"][f"{i}-{mode}"]["host"]["pagingObserved"] for mode in ("off", "on")
        )
    ]
    return dict(
        allPairs=effects(runs),
        pairsWithoutHostPaging=clean,
        withoutHostPaging=effects([runs[i] for i in clean]),
    )


def timings(prefix):
    with (
        prefix.with_suffix(".csv").open() as ledger,
        prefix.with_suffix(".samples").open("rb") as samples,
    ):
        reader = csv.reader(ledger, delimiter="\t")
        fields = [s.strip() for s in next(reader)]
        slot, total, count = (fields.index(k) for k in ("slot", "totalTime", "blockBytes"))
        for row in reader:
            raw = samples.read(SAMPLE.size)
            if len(raw) != SAMPLE.size:
                raise ValueError("missing commitment sample")
            block, epoch, elapsed = struct.unpack_from(">QQQ", raw)
            if block != int(row[slot]):
                raise ValueError("ledger and sample slots disagree")
            yield (epoch, block, int(row[count + 1])), (int(row[total]), elapsed)
        if samples.read(1):
            raise ValueError("extra commitment sample")


def joined(streams):
    previous = -1
    for records in zip(*streams, strict=True):
        key = records[0][0]
        if key[1] <= previous or any(k != key for k, _ in records):
            raise ValueError("runs have different or unordered blocks")
        previous = key[1]
        yield (*key, *(value for _, reading in records for value in reading))


def export(directory, path, order=ORDER):
    streams = [timings(directory / name) for name in order]
    with (
        path.open("xb") as out,
        GzipFile(filename="", mode="wb", fileobj=out, mtime=0, compresslevel=6) as zipped,
        TextIOWrapper(zipped, encoding="ascii", newline="") as stream,
    ):
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(header(order))
        writer.writerows(joined(streams))


def check(results, path):
    state = json.loads((results / "pilot.json").read_text())
    summary = json.loads((results / "summary.json").read_text())
    order = run_order(state)
    columns = header(order)
    compare_reference(results, rounds=len(order) // 2)
    tables = []
    for name in order:
        with (results / f"{name}.csv").open() as f:
            tables.append(list(csv.DictReader(f)))
    times = [array("Q") for _ in order]
    hooks = [array("Q") for _ in order]
    transactions = 0
    with gzip_open(path, "rt", encoding="ascii") as f:
        reader = csv.reader(f)
        if next(reader) != columns:
            raise ValueError("unexpected timing columns")
        previous = -1
        for rows in zip(*tables, strict=True):
            first = rows[0]
            begin = len(times[0])
            count = int(first["blocks"])
            txs = 0
            for offset in range(count):
                row = list(map(int, next(reader)))
                if len(row) != len(columns) or min(row) < 0:
                    raise ValueError("malformed timing row")
                epoch, slot, tx = row[:3]
                if epoch != int(first["epoch"]) or slot <= previous:
                    raise ValueError("unexpected epoch or slot")
                if offset == 0 and slot != int(first["firstSlot"]):
                    raise ValueError("unexpected start slot")
                txs += tx
                previous = slot
                for j in range(len(order)):
                    us, ns = row[3 + 2 * j : 5 + 2 * j]
                    times[j].append(us * 1000 + ns)
                    hooks[j].append(ns)
            if txs != int(first["transactions"]) or previous != int(first["lastSlot"]):
                raise ValueError("unexpected epoch totals")
            transactions += txs
            for j, record in enumerate(rows):
                for field in (
                    "epoch",
                    "firstSlot",
                    "lastSlot",
                    "blocks",
                    "transactions",
                ):
                    if first[field] != record[field]:
                        raise ValueError("different epoch windows")
                t, h = times[j][begin:], hooks[j][begin:]
                expected = dict(
                    validationNs=sum(t),
                    validationP99Ns=percentile(t, 0.99),
                    hookNs=sum(h),
                    firstHookNs=h[0],
                    hookP99Ns=percentile(h, 0.99),
                )
                if any(int(record[k]) != v for k, v in expected.items()):
                    raise ValueError(f"epoch timing mismatch for {order[j]} at {epoch}")
        if next(reader, None) is not None:
            raise ValueError("trailing timings")
    if len(times[0]) != summary["blocks"] or transactions != summary["transactions"]:
        raise ValueError("block or transaction count mismatch")
    if len(summary["runs"]) != len(order) // 2:
        raise ValueError("wrong number of comparisons")
    for name, t, h in zip(order, times, hooks, strict=True):
        pair, mode = name.split("-")
        run = summary["runs"][int(pair)]
        sample = state["samples"][name]
        if window(sample["before"], sample["after"]) != sample["host"]:
            raise ValueError("inconsistent host counters")
        if not sample["complete"]:
            raise ValueError("incomplete timing interval")
        if state.get("encoder"):
            check_cgroup(
                sample["cgroupBefore"],
                sample["cgroupAfter"],
                track_paging=state.get("trackPaging", False),
            )
        elif sample["host"]["pagingObserved"]:
            raise ValueError("ineligible timing interval")
        expected = dict(
            **sample["process"],
            p99ValidationNs=percentile(t, 0.99),
            p99HookNs=percentile(h, 0.99),
            maxHookNs=max(h),
            hookNs=sum(h),
            medianHookNs=median(h),
        )
        if run[mode] != expected or compare(run["on"], run["off"]) != run["delta"]:
            raise ValueError(f"summary mismatch for {name}")
    if state.get("encoder"):
        return encoder_summary(state, summary)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("results", type=Path)
    cli.add_argument("--export-from", type=Path, help="directory of original analyser outputs")
    args = cli.parse_args()
    target = args.results / "timings.csv.gz"
    if args.export_from:
        from tempfile import TemporaryDirectory

        with TemporaryDirectory(dir=args.results) as working:
            temp = Path(working) / target.name
            state = json.loads((args.results / "pilot.json").read_text())
            export(args.export_from, temp, run_order(state))
            analysis = check(args.results, temp)
            if analysis:
                (args.results / "bounds.json").write_text(json.dumps(analysis, indent=2) + "\n")
            temp.replace(target)
    else:
        analysis = check(args.results, target)
        if analysis and json.loads((args.results / "bounds.json").read_text()) != analysis:
            raise ValueError("incorrect paired analysis")
    print("All per-block timings agree with the epoch reports and paired comparisons.")
