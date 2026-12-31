"""Diagnose peak memory on the 30-epoch workload. This is not a qualification run."""

import argparse
from bisect import bisect_right
from itertools import groupby
import json
from pathlib import Path
import re
import time
from statistics import correlation
from tempfile import TemporaryDirectory

from qualification import builds, check_plans, verify_binaries
from qualification_host import boundary, check_coverage, verify
from allocation_mainnet import reference
from archive import audit, FIRST, END
from long_sync import encode, read_cbor
from qualification_replay import (
    ARMS,
    ROUNDS,
    BLOCKS,
    check_pass,
    collect_pass,
    retained_log,
)
from replay_mainnet import INITIAL, FINAL, START, replay
from stake import snapshot
from readiness_report import process
from phases import events

# Bracket the candidate and the disabled control with identical upstream
# processes. A second pair changes only the heap growth factor in both arms.
BASE = (
    ("upstream", "U", "2"),
    ("enabled", "E", "2"),
    ("disabled", "D", "2"),
    ("repeat", "U", "2"),
)
TUNED = (("lower-enabled", "E", "1.5"), ("lower-upstream", "U", "1.5"))
MIB = 2**20
SECOND = 10**9


def runtime(log):
    def number(pattern):
        (item,) = re.findall(pattern, log, re.MULTILINE)
        return int(item.replace(",", ""))

    return dict(
        peakHeapMiB=number(r"^\s*([\d,]+) MiB total memory in use"),
        major=number(r"bytes maximum residency \((\d+) sample\(s\)\)"),
        minor=number(r"Gen  +0 +(\d+) colls"),
        copied=number(r"([\d,]+) bytes copied during GC"),
    )


def counters(path):
    # Preserve the original counter lines and omit command paths, machine
    # identifiers and the nonmoving collector's unsigned slop counter.
    log = retained_log(path)
    extra = [
        s.strip()
        for s in path.read_text().splitlines()
        if re.search(
            r"MiB total memory in use|Gen  +0 +\d+ colls|bytes copied during GC", s
        )
    ]
    return log + "\n".join(extra) + "\n"


def heap_series(path):
    heap = []
    for _ in events(path.read_bytes(), heap=heap):
        pass
    heap.sort()
    # Per-second maxima of RTS samples. Live data is only reported after
    # major collections. Keep every such observation with its own timestamp.
    sizes = []
    for second, group in groupby(heap, key=lambda r: r[0] // SECOND):
        row = list(group)
        allocated = [size for _, k, size in row if k == 50]
        blocks = [size for _, k, size in row if k == 91]
        if allocated and blocks:
            sizes.append([second, max(allocated), max(blocks)])
    live = [[ns, size] for ns, kind, size in heap if kind == 51]
    return dict(sizes=sizes, live=live)


def collect(folder, upstream, candidate, work, deadline, plan):
    verify([boundary()], replay=True)
    bins = builds(folder, "replay", upstream, candidate)
    epochs = audit(work, FIRST, END)
    if (
        epochs[0]["ancestor"] != INITIAL
        or epochs[-1]["tip"] != FINAL
        or sum(e["blocks"] for e in epochs) != BLOCKS
    ):
        raise ValueError("wrong replay inputs")
    state = work / "full/db/ledger" / str(START) / "state"
    initial = snapshot(state, FIRST - 1)[FIRST]
    raw = folder / "raw"
    raw.mkdir()
    for name, arm, factor in plan:
        if name == "lower-enabled" and plan != TUNED:
            elapsed = max(
                read_cbor(folder, n)["metrics"]["processSeconds"] for n, _, _ in BASE
            )
            if deadline - time.time() < 2.4 * elapsed + 120:
                print("Insufficient time for both optional passes", flush=True)
                break
        verify_binaries(folder, bins)
        prefix = raw / name
        before = boundary()
        verify([before], replay=True)
        marker = folder / "active"
        marker.with_suffix(".tmp").write_text(name)
        marker.with_suffix(".tmp").replace(marker)
        try:
            replay(
                bins["stock" if arm == "U" else "candidate"],
                work,
                prefix,
                arm == "E",
                BLOCKS,
                encoder=arm == "E",
                upstream=arm == "U",
                memory_factor=factor,
                timeout=int(deadline - time.time()),
            )
        finally:
            marker.unlink()
        after = boundary()
        path = prefix.with_suffix(".log")
        record = dict(
            name=name,
            arm=arm,
            factor=factor,
            before=before,
            after=after,
            log=counters(path),
        )
        record["heap"] = heap_series(prefix.with_suffix(".eventlog"))
        collect_pass(record, prefix, work, epochs, arm, initial)
        encode(folder / (name + ".cbor.gz"), record)
        print(name, runtime(record["log"]), record["metrics"], flush=True)
        verify([before, after])
        verify_binaries(folder, bins)


def verify_heap(row, metrics, stats):
    heap = row["heap"]
    live, sizes = heap["live"], heap["sizes"]
    if (
        not live
        or not sizes
        or len(live) != stats["major"]
        or max(value for _, value in live) != metrics["maximumResidency"]
        or any(t < 0 or v < 0 for t, v in live)
        or any(a[0] >= b[0] for a, b in zip(live, live[1:]))
        or any(a[0] >= b[0] for a, b in zip(sizes, sizes[1:]))
        or any(t < 0 or not 0 < blocks <= heap_bytes for t, heap_bytes, blocks in sizes)
        or max(v for _, v, _ in sizes) > stats["peakHeapMiB"] * MIB
        or max(live[-1][0] / SECOND, sizes[-1][0]) > metrics["processSeconds"] + 1
    ):
        raise ValueError("inconsistent RTS heap trace")


def process_summary(samples, row, metrics, starts):
    times = [r["ns"] for r in samples]
    before, after = row["before"]["ns"], row["after"]["ns"]
    if (
        not times
        or max(b - a for a, b in zip([before] + times, times + [after])) > 5 * SECOND
        or not before <= times[0] <= times[-1] <= after
        or any(a >= b for a, b in zip(times, times[1:]))
    ):
        raise ValueError("process sampling gap")
    slots = [r["slot"] for r in samples if r["slot"] is not None]
    if starts is None:
        if slots:
            raise ValueError("unexpected progress without a ledger CSV")
    elif (
        not slots
        or slots != sorted(slots)
        or slots[0] < starts[0]
        or slots[-1] < starts[-1]
        or slots[-1] > int(reference()[-1]["lastSlot"])
    ):
        raise ValueError("invalid replay progress")
    for sample in samples:
        if (
            sample["VmRSS"]
            != sum(sample[k] for k in ("RssAnon", "RssFile", "RssShmem"))
            or sample["VmRSS"] > sample["VmHWM"]
            or not 0 <= sample.get("LazyFree", 0) <= sample.get("Rss", 0)
        ):
            raise ValueError("invalid process counters")
    peak = max(samples, key=lambda r: r["VmRSS"])
    # VmHWM can include a transient peak between observations. Leave the
    # time unknown if no RSS sample reaches 99% of the external maximum.
    near = next(
        (r for r in samples if 100 * r["VmRSS"] >= 99 * metrics["peakRss"]), None
    )
    high = max(r["VmHWM"] for r in samples)
    if abs(high - metrics["peakRss"]) > 0.01 * metrics["peakRss"]:
        raise ValueError("sampled high water mark differs from GNU time by over 1%")
    scans = [r for r in samples if "LazyFree" in r]
    epochs = {}
    for r in samples:
        epoch = (
            str(FIRST - 1 + bisect_right(starts, r["slot"])) if r["slot"] else "startup"
        )
        epochs[epoch] = max(epochs.get(epoch, 0), r["VmRSS"])
    return dict(
        observations=len(samples),
        observedHwm=high,
        peakSample=peak,
        nearPeakAfterNs=near["ns"] - before if near else None,
        nearPeakSlot=near["slot"] if near else None,
        maxLazyFree=max((r["LazyFree"] for r in scans), default=None),
        scans=len(scans),
        rssByProgress=epochs if starts is not None else None,
    )


def schedule(names):
    for plan in (BASE, TUNED, BASE + TUNED):
        if names == {n for n, _, _ in plan}:
            return plan
    raise ValueError("incomplete memory trial")


def changes(runs):
    plan = schedule(set(runs))
    pairs = (
        []
        if plan == TUNED
        else [
            ("enabled", "upstream"),
            ("enabled", "disabled"),
            ("disabled", "upstream"),
            ("repeat", "upstream"),
            ("enabled", "repeat"),
        ]
    )
    if plan != BASE:
        pairs.append(("lower-enabled", "lower-upstream"))
    if plan == BASE + TUNED:
        pairs.extend(
            [
                ("lower-enabled", "enabled"),
                ("lower-upstream", "upstream"),
                ("lower-upstream", "repeat"),
            ]
        )
    result = {}
    for candidate, control in pairs:
        a, b = runs[candidate], runs[control]
        result[f"{candidate}/{control}"] = dict(
            peakRssPct=100 * (a["peakRss"] / b["peakRss"] - 1),
            peakRssBytes=a["peakRss"] - b["peakRss"],
            peakHeapMiB=a["peakHeapMiB"] - b["peakHeapMiB"],
            allocationBytes=a["allocatedBytes"] - b["allocatedBytes"],
            replayPct=100 * (a["replayNs"] / b["replayNs"] - 1),
        )
    return result


def report(folder, export=False):
    check_plans(read_cbor(folder, "plans"), True)
    trial = json.loads((folder / "trial.json").read_text())
    if (
        trial["workload"] != "replay"
        or set(trial["binaries"]) != {"stock", "candidate"}
        or len(set(trial["binaries"].values())) != 2
        or not all(re.fullmatch("[0-9a-f]{64}", v) for v in trial["binaries"].values())
    ):
        raise ValueError("unexpected binaries")
    for label in ("monitor", "process"):
        path = folder / (label + ".jsonl")
        if export:
            encode(
                folder / (label + ".cbor.gz"),
                [json.loads(line) for line in path.read_text().splitlines()],
            )
    monitor, samples = (read_cbor(folder, label) for label in ("monitor", "process"))
    plan = schedule(
        {p.name.removesuffix(".cbor.gz") for p in folder.glob("*.cbor.gz")}
        - {"monitor", "plans", "process"}
    )
    if [k for k, _ in groupby(samples, key=lambda r: r["name"])] != [
        n for n, _, _ in plan
    ]:
        raise ValueError("unexpected process order")
    ref = reference()
    starts = [int(r["firstSlot"]) for r in ref]
    result, bounds, pools = {}, [], set()
    for name, arm, factor in plan:
        row = read_cbor(folder, name)
        if (row["name"], row["arm"], row["factor"]) != (name, arm, factor):
            raise ValueError("wrong process or block order")
        bounds.append((row["before"], row["after"]))
        metrics = check_pass(row, arm, ref, pools)
        stats = runtime(row["log"])
        verify_heap(row, metrics, stats)
        mem = process_summary(
            [r for r in samples if r["name"] == name], row, metrics, starts
        )
        heap = row["heap"]
        result[name] = dict(
            factor=factor,
            **metrics,
            **stats,
            **mem,
            peakLiveAtNs=max(heap["live"], key=lambda s: s[1])[0],
            firstHeapPeak=max(heap["sizes"], key=lambda s: s[1]),
            firstBlocksPeak=max(heap["sizes"], key=lambda s: s[2]),
        )
    if len(pools) != 1:
        raise ValueError("different pool inputs")
    return dict(
        host=monitor[0]["config"],
        environment=check_coverage(monitor, bounds, True),
        runs=result,
        changes=changes(result),
    )


def checked(folder, export=False):
    summary = report(folder, export)
    path = folder / "summary.json"
    if export:
        path.write_text(json.dumps(summary, indent=2) + "\n")
    elif json.loads(path.read_text()) != summary:
        raise ValueError("summary changed")
    return summary


def compare_followup(base, first, lower, second):
    # The two reservations of the same CPU partition have separate monitors.
    # Never interpolate observations across the gap between them.
    if (
        schedule(set(first["runs"])) != BASE
        or schedule(set(second["runs"])) != TUNED
        or first["host"] != second["host"]
        or (base / "trial.json").read_bytes() != (lower / "trial.json").read_bytes()
        or read_cbor(base, "plans") != read_cbor(lower, "plans")
        or read_cbor(base, "enabled")["pools"]
        != read_cbor(lower, "lower-enabled")["pools"]
        or read_cbor(base, "repeat")["after"]["ns"]
        >= read_cbor(lower, "lower-enabled")["before"]["ns"]
    ):
        raise ValueError("unmatched heap growth trials")
    return changes(first["runs"] | second["runs"])


def baseline(archive, logs):
    """Reconnect the recovered RTS counters to the six original paired runs."""
    records = json.loads((archive / "summary.json").read_text())["results"]["rounds"]
    expected = {f"{i}-{ARMS[arm]}" for i, order in enumerate(ROUNDS) for arm in order}
    if set(logs) != expected or len(records) != len(ROUNDS):
        raise ValueError("incomplete original replay")
    rounds = []
    for i, (order, published) in enumerate(zip(ROUNDS, records, strict=True)):
        runs = {}
        for arm in order:
            name = f"{i}-{ARMS[arm]}"
            row = read_cbor(archive, name)
            raw = logs[name]
            with TemporaryDirectory() as tmp:
                path = Path(tmp) / "run.log"
                path.write_text(raw)
                if (
                    row["arm"] != arm
                    or row["name"] != name
                    or retained_log(path) != row["log"]
                    or counters(path) != raw
                    or process(path, common_clock=True) != row["metrics"]
                ):
                    raise ValueError("original log mismatch")
            if any(published[arm][k] != v for k, v in row["metrics"].items()):
                raise ValueError("original metrics disagree")
            runs[arm] = dict(**row["metrics"], **runtime(raw))
        rounds.append(runs)
    return paired_summary(rounds)


def paired_summary(rounds):
    spans = {}
    for arm in ARMS:
        samples = [r[arm] for r in rounds]
        rss = [x["peakRss"] for x in samples]
        alloc = [x["allocatedBytes"] for x in samples]
        spans[arm] = dict(
            minRss=min(rss),
            maxRss=max(rss),
            rssRangePct=100 * (max(rss) / min(rss) - 1),
            allocationRangePct=100 * (max(alloc) / min(alloc) - 1),
        )
    paired = []
    for i, runs in enumerate(rounds):
        delta = {}
        for pair in ("EU", "ED", "DU"):
            a, b = (runs[arm] for arm in pair)
            delta[pair] = dict(
                rssPct=100 * (a["peakRss"] / b["peakRss"] - 1),
                rssBytes=a["peakRss"] - b["peakRss"],
                heapMiB=a["peakHeapMiB"] - b["peakHeapMiB"],
                liveBytes=a["maximumResidency"] - b["maximumResidency"],
                allocationBytes=a["allocatedBytes"] - b["allocatedBytes"],
            )
        paired.append(dict(round=i + 1, runs=runs, differences=delta))
    samples = [v for runs in rounds for v in runs.values()]
    return dict(
        spans=spans,
        rounds=paired,
        peakHeapRssCorrelation=round(
            correlation(
                [r["peakRss"] for r in samples], [r["peakHeapMiB"] for r in samples]
            ),
            6,
        ),
    )


def check_original(folder, raw=None):
    archive = folder.parent / "qualification/replay"
    path = folder / "original.json"
    if raw:
        logs = {
            f"{i}-{ARMS[arm]}": counters(raw / f"{i}-{ARMS[arm]}.log")
            for i, order in enumerate(ROUNDS)
            for arm in order
        }
        path.write_text(
            json.dumps(dict(logs=logs, summary=baseline(archive, logs)), indent=2)
            + "\n"
        )
    original = json.loads(path.read_text())
    if baseline(archive, original["logs"]) != original["summary"]:
        raise ValueError("changed original replay analysis")
    print("Verified 18 original process logs against the 30-epoch archive")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    options = cli.add_mutually_exclusive_group()
    options.add_argument(
        "--run", type=Path, nargs=3, metavar=("UPSTREAM", "CANDIDATE", "DATA")
    )
    options.add_argument("--export", action="store_true")
    options.add_argument("--original", action="store_true")
    options.add_argument("--extract", type=Path, metavar="RAW_LOGS")
    cli.add_argument("--deadline", type=int)
    modes = cli.add_mutually_exclusive_group()
    modes.add_argument(
        "--tuned", action="store_true", help="append lower growth if time permits"
    )
    modes.add_argument(
        "--lower-only", action="store_true", help="run the lower growth pair separately"
    )
    options.add_argument("--compare", type=Path, metavar="LOWER_TRIAL")
    args = cli.parse_args()
    if (args.tuned or args.lower_only) and not args.run:
        cli.error("heap settings require --run")
    if args.original or args.extract:
        check_original(args.folder, args.extract)
    elif args.run:
        if not args.deadline:
            cli.error("set a Unix timestamp for the deadline")
        collect(
            args.folder.resolve(),
            *(p.resolve() for p in args.run),
            args.deadline,
            TUNED if args.lower_only else BASE + (TUNED if args.tuned else ()),
        )
    else:
        summary = checked(args.folder, args.export)
        total = len(summary["runs"])
        if args.compare:
            second = checked(args.compare)
            result = compare_followup(args.folder, summary, args.compare, second)
            print(json.dumps(result, indent=2))
            total += len(second["runs"])
        print("Verified", total, "30-epoch memory traces")
