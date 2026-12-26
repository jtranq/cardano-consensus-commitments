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


def run_order(state, *, interrupted=False):
    order = ENCODER_ORDER if state.get("encoder") else ORDER
    if tuple(state["order"]) != order:
        raise ValueError("unexpected order")
    if interrupted:
        if state["verified"] is not False or not state.get("encoder"):
            raise ValueError("expected an interrupted encoder series")
        # Include every completed pair from the start. A gap or a full
        # series that failed verification is not an interrupted replay.
        measured = [name for name in order if name in state["samples"]]
        complete = [name for name in measured if state["samples"][name]["complete"]]
        n = len(complete)
        if (
            n < 2
            or n == len(order)
            or complete != list(order[:n])
            or measured not in (list(order[:n]), list(order[: n + 1]))
        ):
            raise ValueError("no uninterrupted prefix of complete pairs")
        order = order[: n - n % 2]
    elif state["verified"] is not True:
        raise ValueError("incomplete pilot")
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


def epoch_misses(epoch, measurements):
    """Recompute the two p99s separately before comparing a missed epoch."""
    misses = []
    for pair in range(len(measurements) // 2):
        on, off = (measurements[f"{pair}-{mode}"] for mode in ("on", "off"))
        delta = on[0] - off[0]
        if delta >= 1_000_000:
            misses.append(
                dict(
                    epoch=epoch,
                    pair=pair,
                    validationP99DeltaNs=delta,
                    ledgerOnlyP99DeltaNs=on[1] - off[1],
                )
            )
    return misses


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


def check(results, path, *, interrupted=False):
    state = json.loads((results / "pilot.json").read_text())
    summary = json.loads((results / "summary.json").read_text())
    order = run_order(state, interrupted=interrupted)
    columns = header(order)
    compare_reference(results, rounds=len(order) // 2)
    tables = []
    for name in order:
        with (results / f"{name}.csv").open() as f:
            tables.append(list(csv.DictReader(f)))
    times = [array("Q") for _ in order]
    hooks = [array("Q") for _ in order]
    transactions = 0
    misses = []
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
            measurements = {}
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
                if state.get("encoder"):
                    # Strip the direct timer from each block before ranking.
                    ledger = [x - y for x, y in zip(t, h, strict=True)]
                    measurements[order[j]] = (
                        expected["validationP99Ns"],
                        percentile(ledger, 0.99),
                    )
            misses.extend(epoch_misses(epoch, measurements))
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
        analysis = encoder_summary(state, summary)
        analysis.update(
            plannedPairs=len(state["order"]) // 2,
            includedPairs=len(order) // 2,
            interrupted=interrupted,
            epochValidationMisses=misses,
        )
        return analysis


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("results", type=Path)
    cli.add_argument("--export-from", type=Path, help="directory of original analyser outputs")
    cli.add_argument(
        "--interrupted",
        action="store_true",
        help="check all completed pairs before an interrupted encoder pass",
    )
    args = cli.parse_args()
    target = args.results / "timings.csv.gz"
    if args.export_from:
        from tempfile import TemporaryDirectory

        with TemporaryDirectory(dir=args.results) as working:
            temp = Path(working) / target.name
            state = json.loads((args.results / "pilot.json").read_text())
            export(args.export_from, temp, run_order(state, interrupted=args.interrupted))
            analysis = check(args.results, temp, interrupted=args.interrupted)
            if analysis:
                (args.results / "bounds.json").write_text(json.dumps(analysis, indent=2) + "\n")
            temp.replace(target)
    else:
        analysis = check(args.results, target, interrupted=args.interrupted)
        if analysis and json.loads((args.results / "bounds.json").read_text()) != analysis:
            raise ValueError("incorrect paired analysis")
    if args.interrupted:
        print("Interrupted series. Checked the completed pairs only.")
    else:
        print("All per-block timings agree with the epoch reports and paired comparisons.")
