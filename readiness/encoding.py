"""Compare two commitment encoders on the same pool rows and signed forks."""

import argparse
import csv
import gzip
from io import StringIO
import json
from pathlib import Path
import platform
from statistics import median
import subprocess
import tempfile
import time

from fork_compare import candidates, summarize
from fork_runner import check_environment, counters, once, schedule
from fork_schedule import audit, plan
from linux_trial import digest
from pool_cost import fixture
from readiness_report import change
from scheduled import order
from scheduled_report import bounds
from wan_report import load, read, write

# Use the five-position crossover from the fixed-schedule experiment.
LABELS = dict(off="off", repeat="repeat", tx="newOff", stake="newOn", on="on")
NETWORK = dict(off="off", repeat="off", on="on", newOff="off", newOn="on")


def design():
    for i, row in enumerate(order()):
        for key in row:
            yield i, LABELS[key]


def swaps():
    if platform.system() == "Darwin":
        text = subprocess.check_output(["vm_stat"], text=True)
        vm = dict(row.split(":") for row in text.splitlines() if ":" in row)
        return [int(vm[key].strip().rstrip(".")) for key in ("Swapins", "Swapouts")]
    vm = dict(line.split() for line in Path("/proc/vmstat").read_text().splitlines())
    return [int(vm["pswpin"]), int(vm["pswpout"])]


def record(path, obj):
    path.write_bytes(
        gzip.compress(json.dumps(obj, separators=(",", ":")).encode(), mtime=0)
    )


def roots_order():
    for i in range(10):
        for key in ("old", "new") if i % 2 == 0 else ("new", "old"):
            yield i, key


def check_linux(before, after):
    for record in (before, after):
        check_environment(record)
    for key in (
        "cpus",
        "cores",
        "cpuLimit",
        "memoryLimit",
        "swapLimit",
        "throttled",
        "throttledUs",
    ):
        if before[key] != after[key]:
            raise ValueError(f"Linux environment changed: {key}")
    if any(after[k] < before[k] for k in ("swapIn", "swapOut")):
        raise ValueError("host swap counter reset")


def check_builds(manifest):
    expected = {"old", "new", "oldRoot", "newRoot"}
    builds = manifest["builds"]
    if set(builds) != expected or len(set(builds.values())) != len(expected):
        raise ValueError("four distinct builds required")


def run(base, out, pools, old_root, new_root, old, new):
    out.mkdir()
    binaries = dict(old=old, new=new, oldRoot=old_root, newRoot=new_root)
    manifest = dict(
        os=platform.system(),
        arch=platform.machine(),
        kernel=platform.release(),
        builds={k: digest(v) for k, v in binaries.items()},
        pools=digest(pools),
    )
    check_builds(manifest)
    if manifest["os"] == "Linux":
        manifest["before"] = counters()
        check_environment(manifest["before"])
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        inputs = audit(base / "fork-replay", tmp / "blocks")
        path = tmp / "stake.bin"
        expected = fixture(pools, base / "0-on.csv", path)
        (out / "pools.bin.gz").write_bytes(gzip.compress(pools.read_bytes(), mtime=0))
        roots = []
        for i, key in roots_order():
            args = [
                binaries[key + "Root"],
                path,
                "PoolRoot",
                "+RTS",
                "-T",
                "-A16m",
                "-RTS",
            ]
            lines = subprocess.check_output(args, text=True)
            rows = list(csv.DictReader(StringIO(lines)))
            if [(r["epoch"], r["root"]) for r in rows] != list(expected.items()):
                raise ValueError("stake digest changed")
            roots.append(dict(round=i, build=key, rows=rows))
        record(out / "roots.json.gz", roots)
        for i, label in design():
            build = "new" if label.startswith("new") else "old"
            mode = NETWORK[label]
            source = tmp / "blocks" / mode
            key = schedule(source)
            if key != inputs[mode]["schedule"]:
                raise ValueError("different block fixture")
            with tempfile.TemporaryDirectory(dir=tmp) as work:
                before = swaps()
                start = time.monotonic_ns()
                trace = once(binaries[build], source, Path(work))
                trace.update(
                    label=label,
                    mode=mode,
                    schedule=key,
                    round=i,
                    build=manifest["builds"][build],
                    before=before,
                    after=swaps(),
                    startedNs=start,
                )
            record(out / f"{i}-{label}.json.gz", trace)
            print(i, label, len(trace["marks"]), flush=True)
    if manifest["os"] == "Linux":
        manifest["after"] = counters()
    write(out / "host.json", manifest)


def check_roots(samples, reference):
    with reference.open() as f:
        expected = [(r["epoch"], r["stakeRoot"]) for r in csv.DictReader(f)]
    if [int(e) for e, _ in expected] != list(range(640, 670)):
        raise ValueError("unexpected mainnet window")
    pairs = [{} for _ in range(10)]
    for (i, name), item in zip(roots_order(), samples, strict=True):
        rows = item["rows"]
        if (item["round"], item["build"]) != (i, name) or [
            (r["epoch"], r["root"]) for r in rows
        ] != expected:
            raise ValueError("different stake roots or run order")
        for key in ("ns", "allocatedBytes"):
            if any(int(x[key]) <= 0 for x in rows):
                raise ValueError("nonpositive measurement")
        pairs[i][name] = {
            k: median(int(r[k]) for r in rows) for k in ("ns", "allocatedBytes")
        }
    return compare(pairs, "new", "old")


def compare(rounds, enabled, control):
    left, right = [[r[label] for r in rounds] for label in (enabled, control)]
    result = {}
    for field in left[0]:
        xs = [row[field] for row in left]
        ys = [row[field] for row in right]
        differences = [x - y for x, y in zip(xs, ys, strict=True)]
        percentages = [change(x, y) for x, y in zip(xs, ys, strict=True)]
        result[field] = dict(
            control=median(ys),
            candidate=median(xs),
            delta=bounds(differences),
            paired=differences,
            percent=bounds(percentages),
        )
        if field == "peakRssBytes":
            result[field]["atLeastTwoPercent"] = sum(x >= 2 for x in percentages)
        elif field in ("firstP99Ns", "lastP99Ns"):
            result[field]["atLeastOneMs"] = sum(x >= 10**6 for x in differences)
    return result


def replay_sample(trace, i, label, host, inputs):
    mode = NETWORK[label]
    binary = host["builds"]["new" if label.startswith("new") else "old"]
    if (
        trace["round"],
        trace["label"],
        trace["mode"],
        trace["build"],
        trace["schedule"],
    ) != (i, label, mode, binary, inputs[mode]["schedule"]):
        raise ValueError("incorrect build, label or inputs")
    rows = list(candidates(trace, mode == "on", plan(), marked=False))
    result = summarize(trace, rows, False)
    if (
        result["forcedSlots"] != [5628, 19614, 33642]
        or result["switch"]["count"] != 130
    ):
        raise ValueError("different fork or reward schedule")
    return dict(
        threadBytes=result["threadBytes"],
        allocatedBytes=result["allocatedBytes"],
        peakRssBytes=result["peakRssBytes"],
        coldBytes=rows[0]["threadBytes"],
        firstP99Ns=result["all"]["wholeNs"]["p99"],
        lastP99Ns=result["all"]["lastNs"]["p99"],
        elapsedNs=result["elapsedNs"],
    )


def report(base, out):
    inputs = audit(base / "fork-replay")
    host = read(out / "host.json")
    if host["os"] == "Linux":
        check_linux(host["before"], host["after"])
    check_builds(host)
    with tempfile.TemporaryDirectory() as tmp:
        pools = Path(tmp) / "pools.bin"
        pools.write_bytes(gzip.decompress((out / "pools.bin.gz").read_bytes()))
        if digest(pools) != host["pools"]:
            raise ValueError("different stake input")
        fixture(pools, base / "0-on.csv", Path(tmp) / "stake.bin")
    cold = check_roots(load(out / "roots.json.gz"), base / "0-on.csv")
    stop = 0
    rounds = [{} for _ in range(10)]
    counters = []
    for i, label in design():
        trace = load(out / f"{i}-{label}.json.gz")
        if trace["startedNs"] <= stop or trace["elapsedNs"] <= 0:
            raise ValueError("invalid process order")
        stop = trace["startedNs"] + trace["elapsedNs"]
        swap = [b - a for a, b in zip(trace["before"], trace["after"], strict=True)]
        if len(swap) != 2 or min(swap) < 0:
            raise ValueError("invalid swap readings")
        counters.append(swap)
        rounds[i][label] = replay_sample(trace, i, label, host, inputs)
    return dict(
        cold=cold,
        runs=len(counters),
        swapIn=sum(x for x, y in counters),
        swapOut=sum(y for x, y in counters),
        runsWithSwap=sum(any(c) for c in counters),
        original=compare(rounds, "on", "off"),
        candidate=compare(rounds, "newOn", "newOff"),
        control=compare(rounds, "repeat", "off"),
        builds=compare(rounds, "newOn", "on"),
        disabled=compare(rounds, "newOff", "off"),
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("base", type=Path, help="results/readiness")
    cli.add_argument("out", type=Path)
    cli.add_argument(
        "--run",
        nargs=5,
        type=Path,
        metavar=("POOLS", "OLD_ROOT", "NEW_ROOT", "OLD", "NEW"),
    )
    args = cli.parse_args()
    dest = args.out / "summary.json"
    if args.run:
        run(args.base, args.out, *(p.resolve() for p in args.run))
        write(dest, report(args.base, args.out))
    elif read(dest) != report(args.base, args.out):
        raise ValueError("different allocation results")
    print("Verified 600 stake roots and 50 signed fork replays.")
