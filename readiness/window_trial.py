"""Measure the effect of changing only k on the same sequence of block bodies."""

import argparse
from bisect import bisect_right
import json
from math import exp, log
from pathlib import Path
from shutil import copyfile
from statistics import mean
from tempfile import TemporaryDirectory

from window_inputs import BLOCKS, LIMITS, inspect
from fork_compare import candidates
from fork_runner import once, schedule
from linux_trial import digest
from long_sync import encode, read_cbor
from qualification_host import boundary, check_coverage, verify
from readiness_report import percentile
from relay_replay import BUILD, MODE, PRIMARY, design

METERS = ("relay-meter", "window-meter")
DB_EVENTS = {"copy", "delayed", "completed", "snapshot"}


def order():
    for meter in METERS:
        for repeat, arms in enumerate(design(0)):
            for k in LIMITS[::-1] if repeat % 2 else LIMITS:
                for arm in arms:
                    yield meter, repeat, k, arm


def collect(folder, source, upstream, lean):
    roots = dict(stock=upstream, candidate=lean)
    builds = {
        meter: {name: digest(path / meter) for name, path in roots.items()}
        for meter in METERS
    }
    copyfile(source / "inputs.cbor.gz", folder / "inputs.cbor.gz")
    encode(folder / "builds.cbor.gz", builds)
    with TemporaryDirectory(dir=folder) as tmp:
        chains = Path(tmp) / "chains"
        keys = inspect(folder, chains)
        for i, (meter, repeat, k, arm) in enumerate(order()):
            print(i, meter, repeat, k, arm, flush=True)
            mode, build = MODE[arm], BUILD[arm]
            chain = chains / f"{k}-{mode}"
            key = schedule(chain)
            if key != keys[k, mode]:
                raise ValueError("input changed before replay")
            with TemporaryDirectory(dir=tmp) as work:
                start = boundary()
                trace = once(
                    roots[build] / meter,
                    chain,
                    Path(work),
                    require_phases=False,
                    child_rss=True,
                )
                end = boundary()
                run = dict(
                    meter=meter,
                    repeat=repeat,
                    k=k,
                    arm=arm,
                    input=key,
                    binary=builds[meter][build],
                    start=start,
                    end=end,
                    trace=trace,
                )
                encode(folder / f"{i:02}.cbor.gz", run)
                verify([start, end])


def frames(trace, k, diagnostic, candidate):
    markers, db, cpu = [], [], []
    for mark in trace["marks"]:
        if mark[1] in DB_EVENTS:
            db.append(mark)
        elif mark[1] in ("cpuStart", "cpuEnd"):
            cpu.append(mark)
        else:
            markers.append(mark)
    blocks = [(i, i, "extend") for i in range(BLOCKS)]
    base = dict(marks=markers, gc=trace["gc"], phases=[])
    rows = list(candidates(base, False, blocks, marked=False))
    if not diagnostic:
        if db or cpu or trace["phases"]:
            raise ValueError("primary comparison contains extra probes")
        return rows, {}
    if len(cpu) != 2 * BLOCKS or len(trace["phases"]) != (
        2 * BLOCKS if candidate else 0
    ):
        raise ValueError("incomplete diagnostic record")
    submits = []
    for i, row in enumerate(rows):
        submit, push, changing, extend, valid, _ = markers[6 * i : 6 * i + 6]
        submits.append(submit[0])
        start, end = cpu[2 * i : 2 * i + 2]
        if (
            start[1] != "cpuStart"
            or end[1] != "cpuEnd"
            or end[2] < start[2]
            or not submit[0] <= start[0] <= push[0] < extend[0] <= end[0] <= valid[0]
        ):
            raise ValueError("misplaced CPU measurement")
        row["cpuNs"] = end[2] - start[2]
        if candidate:
            previous = push[0]
            for j, label in enumerate(("compare", "prepare")):
                a, b, slot, name = trace["phases"][2 * i + j]
                if name != label or slot != i or not previous <= a <= b <= changing[0]:
                    raise ValueError("misplaced commitment measurement")
                row[label + "Ns"] = b - a
                previous = b
            row["combinedNs"] = row["compareNs"] + row["prepareNs"]
    copies, snapshots = [], []
    for when, kind, slot in db:
        height = bisect_right(submits, when) - 1
        if kind == "copy":
            if slot != len(copies) or height < slot + k:
                raise ValueError("invalid immutable copy sequence")
            copies.append(height)
        else:
            snapshots.append([height, kind, slot])
    return rows, dict(
        copyCount=len(copies),
        firstCopy=copies[0] if copies else None,
        snapshots=snapshots,
    )


def step(a, b, k, field="wholeNs"):
    """Same-height ratio cancels demand differences between adjacent windows."""

    def ratio(lo):
        return exp(mean(log(a[i][field] / b[i][field]) for i in range(lo, lo + 100)))

    return round(100 * (ratio(k) / ratio(k - 100) - 1), 3)


def describe(rows):
    def p99(key):
        return round(percentile([r[key] for r in rows], 0.99) / 1e6, 6)

    fields = (
        "wholeNs",
        "submitNs",
        "gcNs",
        "cpuNs",
        "compareNs",
        "prepareNs",
        "combinedNs",
    )
    return dict(
        p99Ms={key[:-2]: p99(key) for key in fields if key in rows[0]},
        gcBlocks=sum(r["gcNs"] > 0 for r in rows),
        # Exploratory only. Preserve the actual slow blocks so we can check
        # whether the commitment probes were slow on those same blocks.
        tail=[
            {key: r[key] for key in ("slot", *fields) if key in r}
            for r in sorted(rows, key=lambda item: -item["wholeNs"])[:11]
        ],
    )


def report(folder):
    builds = read_cbor(folder, "builds")
    if (
        set(builds) != set(METERS)
        or any(set(b) != {"stock", "candidate"} for b in builds.values())
        or len({value for b in builds.values() for value in b.values()}) != 4
    ):
        raise ValueError("expected four distinct builds")
    keys = inspect(folder)
    if len(list(folder.glob("[0-9]*.cbor.gz"))) != len(list(order())):
        raise ValueError("unexpected number of measured processes")
    bounds, times, records = [], {}, []
    for i, (meter, repeat, k, arm) in enumerate(order()):
        run = read_cbor(folder, f"{i:02}")
        if (
            (run["meter"], run["repeat"], run["k"], run["arm"])
            != (meter, repeat, k, arm)
            or run["binary"] != builds[meter][BUILD[arm]]
            or run["input"] != keys[k, MODE[arm]]
        ):
            raise ValueError("unexpected order, binary or input")
        bounds.append((run["start"], run["end"]))
        rows, extra = frames(
            run["trace"], k, meter == METERS[1], BUILD[arm] == "candidate"
        )
        times[meter, repeat, k, arm] = rows
        records.append(
            dict(meter=meter, repeat=repeat, k=k, arm=arm, **describe(rows), **extra)
        )
    monitor = [
        json.loads(row) for row in (folder / "monitor.jsonl").read_text().splitlines()
    ]
    env = check_coverage(monitor, bounds, False)
    comparisons = []
    for meter in METERS:
        for repeat in range(4):
            for k in LIMITS:
                (other,) = set(LIMITS) - {k}
                data = {arm: times[meter, repeat, k, arm] for arm in PRIMARY}
                p99 = {
                    arm: percentile([r["wholeNs"] for r in rows], 0.99)
                    for arm, rows in data.items()
                }
                changes = {
                    arm: step(data[arm], times[meter, repeat, other, arm], k)
                    for arm in PRIMARY
                }
                comparisons.append(
                    dict(
                        meter=meter,
                        repeat=repeat,
                        k=k,
                        deltaP99Ms={
                            arm: (p99[arm] - p99["upstream"]) / 1e6
                            for arm in PRIMARY[1:]
                        },
                        enabledVsDisabledMs=(p99["enabled"] - p99["disabled"]) / 1e6,
                        stepPercent=changes,
                        repeatStepPercent=step(data["repeat"], data["upstream"], k),
                    )
                )
    return dict(
        host=monitor[0]["config"],
        environment=env,
        builds=builds,
        blocks=BLOCKS,
        comparisons=comparisons,
        runs=records,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    command = parser.add_mutually_exclusive_group()
    command.add_argument(
        "--run", type=Path, nargs=3, metavar=("INPUTS", "UPSTREAM", "LEAN")
    )
    command.add_argument("--export", action="store_true")
    args = parser.parse_args()
    if args.run:
        collect(args.folder.resolve(), *(p.resolve() for p in args.run))
    else:
        result = report(args.folder)
        path = args.folder / "summary.json"
        if args.export:
            path.write_text(json.dumps(result, indent=2) + "\n")
        elif json.loads(path.read_text()) != result:
            raise ValueError("summary differs from the retained records")
        print(
            "Checked",
            len(result["runs"]),
            "complete replays of",
            BLOCKS,
            "signed blocks",
        )
