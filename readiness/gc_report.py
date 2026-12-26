"""Check matched ledger traces and compare two controls with an enabled run."""

import argparse
from bisect import bisect_right
import csv
import gzip
import json
from pathlib import Path
from statistics import mean

from gc_trial import COLUMNS, FIRST, END, LABELS, ORDERS, SNAPSHOT, check_environment, reference
from pilot import REFERENCE, ROOT, digest, window, write
from readiness_report import change, percentile


def overlapping(rows, spans):
    # Match half-open intervals. Marking and sweeping can cross block boundaries.
    merged = []
    for a, b in sorted(spans):
        if b <= a:
            raise ValueError("invalid collection interval")
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    ends = [end for _, end in merged]
    for start, end in rows:
        i = bisect_right(ends, start)
        yield i < len(merged) and merged[i][0] < end


def check_process(directory, name, sample, refs):
    if not sample["complete"] or window(sample["before"], sample["after"]) != sample["host"]:
        raise ValueError(f"incomplete or inconsistent process {name}")
    check_environment(sample)
    with (directory / f"{name}-gc.csv").open() as f:
        intervals = [(r["phase"], int(r["beginNs"]), int(r["endNs"])) for r in csv.DictReader(f)]
    if not any(k == "mark" for k, _, _ in intervals):
        raise ValueError("no concurrent mark phases")
    if any(
        k not in ("gc", "mark", "sweep", "sync") or end < start for k, start, end in intervals
    ):
        raise ValueError("unexpected GC record")
    concurrent = [(a, b) for k, a, b in intervals if k in ("mark", "sweep", "sync") and b > a]
    output = {}
    previous = last_time = -1
    with gzip.open(directory / f"{name}.csv.gz", "rt") as f:
        reader = csv.reader(f)
        if next(reader) != COLUMNS:
            raise ValueError("wrong block timing schema")
        for epoch, record in zip(range(FIRST, END), sample["epochs"], strict=True):
            expected = refs[epoch]
            for key in (
                "epoch",
                "firstSlot",
                "lastSlot",
                "blocks",
                "transactions",
                "tip",
                "stakeRoot",
            ):
                if str(record[key]) != expected[key]:
                    raise ValueError("unexpected reference data")
            if name.endswith("X") and record["sequenceSha256"] != expected["sequenceSha256"]:
                raise ValueError("commitment sequence mismatch")
            times, spans, slots = [], [], []
            for _ in range(record["blocks"]):
                e, slot, us, hook, begin, end, major, gc = map(int, next(reader))
                if (
                    e != epoch
                    or slot <= previous
                    or begin < last_time
                    or end <= begin
                    or min(us, hook, gc, major) < 0
                ):
                    raise ValueError("invalid ledger sample")
                previous, last_time = slot, end
                times.append(us * 1000 + hook)
                spans.append((begin, end))
                slots.append(slot)
            if (slots[0], slots[-1], sum(times), percentile(times, 0.99)) != (
                record["firstSlot"],
                record["lastSlot"],
                record["validationNs"],
                record["validationP99Ns"],
            ):
                raise ValueError("inconsistent timings")
            output[epoch] = (slots, times, list(overlapping(spans, concurrent)))
        if next(reader, None) is not None:
            raise ValueError("trailing blocks")
    return output


def comparison(values, relative):
    a, b, x = values
    delta = change if relative else lambda left, right: (left - right) / 1e6
    return dict(
        BminusA=delta(b, a),
        XminusA=delta(x, a),
        XminusB=delta(x, b),
        XminusMean=delta(x, mean((a, b))),
    )


def matched(group):
    slots, times, hits = zip(*group, strict=True)
    if slots[0] != slots[1] or slots[0] != slots[2]:
        raise ValueError("different block sequences")
    keep = [i for i, flags in enumerate(zip(*hits, strict=True)) if not any(flags)]
    if not keep:
        raise ValueError("every block overlaps concurrent work")
    full = [percentile(t, 0.99) for t in times]
    outside = [percentile([t[i] for i in keep], 0.99) for t in times]
    return dict(
        blocks=len(slots[0]),
        overlappingBlocks=[sum(h) for h in hits],
        retainedBlocks=len(keep),
        p99Ns=full,
        outsideNs=outside,
        deltaMs=comparison(full, False),
        outsideDeltaMs=comparison(outside, False),
    )


def analyze(directory, *, interrupted=False):
    info = json.loads((directory / "trial.json").read_text())
    if info["complete"] != (not interrupted) or tuple(info["order"]) != LABELS:
        raise ValueError("trial incomplete or wrong order")
    if (info["referenceSha256"], info["snapshotSha256"], info["inputsSha256"]) != (
        digest(REFERENCE),
        SNAPSHOT,
        digest(ROOT / "readiness/inputs.sha256"),
    ):
        raise ValueError("wrong inputs")
    runs = info["runs"]
    # Only the published stopping point is accepted in interrupted mode.
    labels = LABELS[:4] if interrupted else LABELS
    expected = ("warmup-original", "warmup-root", *labels)
    if interrupted:
        expected += ("1-B",)
        if runs.get("1-B", {}).get("complete") is not False:
            raise ValueError("missing interrupted control")
    if tuple(runs) != expected or not all(runs[n]["complete"] for n in expected[:2]):
        raise ValueError("missing or reordered samples")
    if len({runs[name]["poolSha256"] for name in labels}) != 1:
        raise ValueError("inconsistent pool inputs")
    refs = reference()
    rounds = []
    if interrupted:
        check_process(directory, "1-X", runs["1-X"], refs)
    for i, order in enumerate(ORDERS[: len(labels) // 3]):
        names = [f"{i}-{mode}" for mode in "ABX"]
        group = [check_process(directory, n, runs[n], refs) for n in names]
        epochs = {str(e): matched([s[e] for s in group]) for e in refs}
        metrics = {
            k: comparison([runs[n]["process"][k] for n in names], True)
            for k in ("peakRss", "allocatedBytes", "replayNs", "maximumResidency")
        }
        rounds.append(dict(order=order, epochs=epochs, percent=metrics))
    if interrupted:
        return dict(complete=False, rounds=rounds, unpaired=["1-X"], stoppedDuring="1-B")
    return dict(rounds=rounds)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--create", action="store_true")
    parser.add_argument(
        "--interrupted", action="store_true", help="check the published partial trial"
    )
    args = parser.parse_args()
    result = analyze(args.directory, interrupted=args.interrupted)
    path = args.directory / "summary.json"
    if args.create:
        write(path, result)
    if json.loads(path.read_text()) != result:
        raise ValueError("summary mismatch")
    print("Verified matched rounds:", len(result["rounds"]))
