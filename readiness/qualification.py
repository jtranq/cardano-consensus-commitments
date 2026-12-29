"""Collect and audit the swap-free validation pilot. Run through qualify.sh."""

import argparse
from itertools import islice
import json
from pathlib import Path
import re
from statistics import median
from tempfile import TemporaryDirectory

from allocation import inputs, rows, build_info
from fork_runner import once, schedule
from linux_trial import digest
from long_sync import encode, read_cbor
from pilot_timings import upper_median
from qualification_host import boundary, verify, check_coverage
from relay_replay import BUILD, MODE, design
from relay_report import PAIRS, compare, stats
from testnet import read, write

LAYOUTS = (
    23,
    5,
    18,
    0,
    11,
    17,
    2,
    10,
    9,
    15,
    12,
    13,
    4,
    19,
    16,
    14,
    8,
    20,
    21,
    7,
    6,
    1,
    22,
    3,
)
LIB = ["cardano-commitment-poc", "0.1.0.0", "lib", [], []]


def builds(folder, workload, upstream, candidate):
    historical = workload == "replay"
    exe = "db-analyser" if historical else "relay-meter"
    binaries = {"stock": upstream / exe, "candidate": candidate / exe}
    path = Path("dist-newstyle/cache/plan.json")
    if historical:
        path = Path("ouroboros-consensus") / path
    plans = dict(
        stock=build_info(upstream / path), candidate=build_info(candidate / path)
    )
    check_plans(plans, historical)
    encode(folder / "plans.cbor.gz", plans)
    hashes = {k: digest(p) for k, p in binaries.items()}
    if len(set(hashes.values())) != 2:
        raise ValueError("candidate and control binaries must differ")
    write(folder / "trial.json", dict(workload=workload, binaries=hashes))
    return binaries


def check_plans(plans, historical):
    stock, candidate = plans["stock"], plans["candidate"]
    if (
        stock["toolchain"] != candidate["toolchain"]
        or stock["toolchain"]["os"] != "linux"
        or stock["toolchain"]["compiler-id"] != "ghc-9.6.7"
    ):
        raise ValueError("unexpected toolchain")
    expected = []
    version = "4.1.0.0" if historical else "5.5.0.0"
    for name, v, unit, on, off in stock["packages"]:
        if name == "cardano-commitment-poc" or "commitment-bench" in on:
            raise ValueError("instrumented control")
        if historical and name == "ouroboros-consensus":
            on = sorted(on + ["commitment-bench"])
        expected.append([name, v, unit, on, off])
    expected.append(LIB)
    if historical:
        expected.append([*LIB[:2], "test:commitment-tests", [], []])
    if sorted(expected) != candidate["packages"] or not any(
        name == "ouroboros-consensus" and v == version and unit == "lib"
        for name, v, unit, *_ in stock["packages"]
    ):
        raise ValueError("different package plans")


def verify_binaries(folder, binaries):
    if {k: digest(p) for k, p in binaries.items()} != read(folder / "trial.json")[
        "binaries"
    ]:
        raise ValueError("changed executable")


def run_relay(folder, binaries):
    with TemporaryDirectory() as d:
        work = Path(d)
        layouts = list(islice(inputs(work), 24))
        for i in LAYOUTS:
            name, keys, arrivals, _ = layouts[i]
            records = []
            verify_binaries(folder, binaries)
            for j, order in enumerate(design(i)):
                for arm in order:
                    mode = MODE[arm]
                    source = work / name / mode
                    if schedule(source) != keys[mode]:
                        raise ValueError("signed blocks changed")
                    with TemporaryDirectory(dir=d) as temp:
                        start = boundary()
                        verify([start])
                        record = once(
                            binaries[BUILD[arm]],
                            source,
                            Path(temp),
                            require_phases=False,
                        )
                        end = boundary()
                    record.update(
                        label=arm,
                        mode=mode,
                        build=BUILD[arm],
                        schedule=keys[mode],
                        before=start,
                        after=end,
                        passIndex=j,
                    )
                    records.append(record)
                    verify([start, end])
                    rows(record, arrivals)
            encode(folder / (name + ".cbor.gz"), records)
            print(name, len(records), "runs complete", flush=True)


def relay_report(folder, windows):
    layouts = list(islice(inputs(), 24))
    all_passes = []
    for i in LAYOUTS:
        name, keys, arrivals, _ = layouts[i]
        records = read_cbor(folder, name)
        passes = [{} for _ in range(4)]
        expected = [(j, a) for j, order in enumerate(design(i)) for a in order]
        for r, (j, arm) in zip(records, expected, strict=True):
            mode = MODE[arm]
            if (
                (r["label"], r["mode"], r["build"], r["schedule"], r["passIndex"])
                != (arm, mode, BUILD[arm], keys[mode], j)
                or not 0 < r["elapsedNs"] <= r["after"]["ns"] - r["before"]["ns"]
                or r["marks"][0][0] < 0
                or r["marks"][-1][0] > r["elapsedNs"]
                or any(a < 0 or b > r["elapsedNs"] for a, b in r["gc"])
                or min(r["peakRssBytes"], r["allocatedBytes"], r["residencyBytes"]) <= 0
            ):
                raise ValueError("unexpected order, input or validation interval")
            points = rows(r, arrivals)
            if len(points) != 130:
                raise ValueError("incomplete relay layout")
            passes[j][arm] = dict(**stats(points), rss=r["peakRssBytes"])
            windows.append((r["before"], r["after"]))
        all_passes.append(passes)
    result = compare(all_passes)
    for first, second in PAIRS:
        item = result[first + "Vs" + second.title()]
        rss = [
            [100 * (p[first]["rss"] / p[second]["rss"] - 1) for p in group]
            for group in all_passes
        ]
        item["peakRssPct"] = rss
        item["peakRssMisses"] = sum(v >= 2 for row in rss for v in row)
        for key, values in (("validationNs", item["differencesNs"]), ("rssPct", rss)):
            by_layout = [median(v) for v in values]
            item[key + "ByLayout"] = dict(
                median=median(by_layout), **upper_median(by_layout)
            )
    return dict(layouts=[layouts[i][0] for i in LAYOUTS], comparisons=result)


def report(folder, export=False):
    trial = read(folder / "trial.json")
    replay = trial["workload"] == "replay"
    calibration = trial["workload"] == "calibration"
    expected = {"stock"} if calibration else {"stock", "candidate"}
    if (
        trial["workload"] not in ("relay", "replay", "calibration", "comparison")
        or set(trial["binaries"]) != expected
        or len(set(trial["binaries"].values())) != len(expected)
        or not all(re.fullmatch("[0-9a-f]{64}", v) for v in trial["binaries"].values())
    ):
        raise ValueError("unexpected trial")
    if not calibration:
        check_plans(read_cbor(folder, "plans"), replay)
    windows = []
    if calibration:
        from relay_calibration import report as calibration_report

        results = calibration_report(folder, windows, trial)
    elif trial["workload"] == "comparison":
        from relay_comparison import report as comparison_report

        results = comparison_report(folder, windows, trial)
    elif replay:
        from qualification_replay import hook_diagnostics, order, replay_report

        results = replay_report(folder, windows)
    else:
        results = relay_report(folder, windows)
    if export:
        with (folder / "monitor.jsonl").open() as src:
            samples = [json.loads(line) for line in src]
        encode(folder / "monitor.cbor.gz", samples)
    samples = read_cbor(folder, "monitor")
    observed = check_coverage(samples, windows, replay)
    summary = dict(runs=len(windows), environment=observed, results=results)
    if export:
        write(folder / "summary.json", summary)
    if read(folder / "summary.json") != summary:
        raise ValueError("changed report")
    print(
        "Verified",
        len(windows),
        trial["workload"],
        "runs and",
        len(samples),
        "monitor samples",
    )
    if replay:
        print("Enabled hook only (ns)       total      p99       max")
        for name, arm in order():
            if arm == "E" and not name.startswith("warmup"):
                total, tail, worst = hook_diagnostics(read_cbor(folder, name)["clocks"])
                print(f"{name:<22} {total:11d} {tail:8d} {worst:9d}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    commands = cli.add_subparsers(dest="operation", required=True)
    commands.add_parser("report").add_argument("--export", action="store_true")
    calibration = commands.add_parser("calibration")
    calibration.add_argument("upstream", type=Path)
    calibration.add_argument("fixture", type=Path)
    for workload in ("relay", "replay", "comparison"):
        cmd = commands.add_parser(workload)
        cmd.add_argument("upstream", type=Path)
        cmd.add_argument("candidate", type=Path)
        if workload == "comparison":
            cmd.add_argument("fixture", type=Path)
        if workload == "replay":
            cmd.add_argument("data", type=Path)
            cmd.add_argument("--deadline", type=int, required=True)
    args = cli.parse_args()
    out = args.folder.resolve()
    if args.operation == "report":
        report(out, args.export)
    elif args.operation == "calibration":
        from relay_calibration import run

        verify([boundary()])
        run(out, args.upstream.resolve(), args.fixture.resolve())
    else:
        verify([boundary()], replay=args.operation == "replay")
        binaries = builds(
            out, args.operation, args.upstream.resolve(), args.candidate.resolve()
        )
        if args.operation == "relay":
            run_relay(out, binaries)
        elif args.operation == "comparison":
            from relay_comparison import run

            run(out, binaries, args.fixture.resolve())
        else:
            from qualification_replay import run_replay

            run_replay(out, binaries, args.data.resolve(), args.deadline)
        verify_binaries(out, binaries)
