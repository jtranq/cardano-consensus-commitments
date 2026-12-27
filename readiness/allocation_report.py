"""Recompute paired allocation changes from public event records and root counters."""

import argparse
from collections import defaultdict
from pathlib import Path
import re
from statistics import median

from allocation import ARMS, BUILDS, FORKS, inputs, orders, rows
from allocation_mainnet import bucket, check_traces, report as mainnet
from fork_compare import candidates
from long_sync import read_cbor
from readiness_report import percentile
from testnet import read, write
from wan_report import load


def preparation(keys, arrivals):
    # The same signed siblings were previously replayed with phase markers.
    # This grouping is inferred for the two uninstrumented builds.
    observed = []
    for i in range(6):
        r = load(FORKS / "marked" / f"{i}-on.json.gz")
        if r["schedule"] != keys["on"] or r["mode"] != "on":
            raise ValueError("different marked fork input")
        list(candidates(r, True, arrivals))
        observed.append({s for _, _, s, k in r["phases"] if k.startswith("prepare.")})
    if not all(x == observed[0] for x in observed):
        raise ValueError("inconsistent preparation labels")
    return observed[0]


def check(r, expected, keys, previous):
    j, (build, mode) = expected
    start, elapsed = r["startedNs"], r["elapsedNs"]
    if (r["passIndex"], r["build"], r["mode"], r["schedule"]) != (
        j,
        build,
        mode,
        keys[mode],
    ):
        raise ValueError("wrong pairing or input")
    if (
        start <= previous
        or elapsed <= 0
        or r["marks"][0][0] < 0
        or r["marks"][-1][0] > elapsed
        or min(r[k] for k in ("peakRssBytes", "allocatedBytes", "residencyBytes")) <= 0
    ):
        raise ValueError("invalid execution interval")
    swap = [b - a for a, b in zip(r["before"], r["after"], strict=True)]
    if len(swap) != 2 or min(swap) < 0:
        raise ValueError("invalid swap observations")
    return start + elapsed, swap


def metric(r, points):
    duration = percentile([p["wholeNs"] for p in points], 0.99)
    # Use the first interval at the nearest rank when the clock records a tie.
    tail = next(p for p in points if p["wholeNs"] == duration)
    return dict(
        threadBytes=sum(p["threadBytes"] for p in points),
        processBytes=r["allocatedBytes"],
        peakRssBytes=r["peakRssBytes"],
        p99Ns=duration,
        p99GcNs=tail["gcNs"],
        p99Slot=tail["slot"],
        systemSwap=r["before"] != r["after"],
    )


def increments(by_arm):
    return [by_arm[b, "on"] - by_arm[b, "off"] for b in BUILDS]


def bounds(a):
    return dict(median=median(a), minimum=min(a), maximum=max(a))


def summarize(pairs):
    if any(x <= 0 for x, y in pairs):
        raise ValueError("nonpositive reference allocation")
    return dict(
        count=len(pairs),
        primed=bounds([x for x, y in pairs]),
        lean=bounds([y for x, y in pairs]),
        regressions=sum(y > x for x, y in pairs),
        savingsPct=bounds([100 * (x - y) / x for x, y in pairs]),
    )


def totals(runs):
    def raw(field):
        return [increments({k: d[field] for k, d in row.items()}) for row in runs]

    runtime = {}
    for build in BUILDS:
        times = [r[build, "on"]["p99Ns"] - r[build, "off"]["p99Ns"] for r in runs]
        peak = [
            100 * (r[build, "on"]["peakRssBytes"] / r[build, "off"]["peakRssBytes"] - 1)
            for r in runs
        ]
        slow = [r for r, delta in zip(runs, times, strict=True) if delta >= 10**6]
        clean = [
            r for r in runs if not any(r[build, m]["systemSwap"] for m in ("on", "off"))
        ]
        worst = runs[times.index(max(times))]
        enabled = (build, "on")
        disabled = (build, "off")
        runtime[build] = dict(
            threadIncreasePct=bounds(
                [
                    100 * (r[enabled]["threadBytes"] / r[disabled]["threadBytes"] - 1)
                    for r in runs
                ]
            ),
            pairsWithoutSystemSwap=len(clean),
            missesWithoutSystemSwap=sum(
                r[enabled]["p99Ns"] - r[disabled]["p99Ns"] >= 10**6 for r in clean
            ),
            missesWith1msGc=sum(r[enabled]["p99GcNs"] >= 10**6 for r in slow),
            missesWith1msMoreGc=sum(
                r[enabled]["p99GcNs"] - r[disabled]["p99GcNs"] >= 10**6 for r in slow
            ),
            worstPairIndex=times.index(max(times)),
            worstPair=dict(on=worst[enabled], off=worst[disabled]),
            p99DeltaNs=bounds(times),
            miss1ms=sum(d >= 10**6 for d in times),
            peakRssPct=bounds(peak),
            miss2pct=sum(d >= 2 for d in peak),
        )
    return dict(
        threadBytes=summarize(raw("threadBytes")),
        processBytes=summarize(raw("processBytes")),
        runtime=runtime,
        pairedThreadBytes=raw("threadBytes"),
    )


def groups(passes, counts, steps):
    template = passes[0][ARMS[0]]
    for i, row in enumerate(template):
        if counts is None:
            if row["kind"] != "sibling":
                continue
            group = "preparing" if row["slot"] in steps else "ready"
        else:
            group = bucket(counts[i])
        deltas = [
            increments({k: v[i]["threadBytes"] for k, v in arms.items()})
            for arms in passes
        ]
        yield group, [median(items) for items in zip(*deltas, strict=True)]


def report(folder):
    host = read(folder / "host.json")
    builds = host["binaries"]
    plan = read_cbor(folder, "components")
    if (
        set(builds) != set(BUILDS)
        or len(set(builds.values())) != 2
        or not all(re.fullmatch("[a-f0-9]{64}", h) for h in builds.values())
        or ["cardano-commitment-poc", "0.1.0.0", "lib", [], []] not in plan["packages"]
    ):
        raise ValueError("unmatched binaries")
    sequences = []
    prior = intervals = switches = 0
    counters = []
    bins = defaultdict(list)
    straight = []
    for i, (name, keys, arrivals, counts) in enumerate(inputs()):
        records = read_cbor(folder, name)
        expected = [(j, arm) for j, order in enumerate(orders(i % 24)) for arm in order]
        passes = [{} for _ in range(4)]
        metrics = [{} for _ in range(4)]
        for r, item in zip(records, expected, strict=True):
            prior, swap = check(r, item, keys, prior)
            counters.append(swap)
            j, arm = item
            points = rows(r, arrivals)
            intervals += len(points)
            switches += sum(row["kind"] == "switch" for row in points)
            passes[j][arm] = points
            metrics[j][arm] = metric(r, points)
        steps = preparation(keys, arrivals) if counts is None else None
        for group, summary in groups(passes, counts, steps):
            bins[group].append(summary)
        if counts is None:
            forks = totals(metrics)
        else:
            straight.extend(metrics)
            sequences.append(name)
    if (len(counters), intervals, switches) != (400, 66336, 2080):
        raise ValueError("incomplete chain comparison")
    return dict(
        runs=len(counters),
        validationIntervals=intervals,
        switches=switches,
        runsWithSystemSwap=sum(any(pair) for pair in counters),
        swapPages=list(map(sum, zip(*counters, strict=True))),
        layouts=sequences,
        straight=totals(straight),
        forks=forks,
        byBlock={k: summarize(v) for k, v in bins.items()},
        mainnet=mainnet(folder),
    )


def comparison(folder):
    first, second = folder / "ranges", folder / "final"
    a, b = [read(d / "host.json") for d in (first, second)]
    if (
        any(a[k] != b[k] for k in ("os", "arch", "kernel"))
        or a["binaries"]["primed"] != b["binaries"]["primed"]
        or a["binaries"]["lean"] == b["binaries"]["lean"]
        or read_cbor(first, "components") != read_cbor(second, "components")
    ):
        raise ValueError("changed host, control or package plan")
    check_traces(first, second)
    return dict(ranges=report(first), final=report(second))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--export", action="store_true")
    args = parser.parse_args()
    out = comparison(args.folder)
    path = args.folder / "summary.json"
    if args.export:
        write(path, out)
    if read(path) != out:
        raise ValueError("changed allocation summary")
    print("Checked both comparisons and all mainnet allocation counters.")
