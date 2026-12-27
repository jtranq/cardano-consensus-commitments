"""Check the fixed schedules and compare forging latency within each block layout."""

import argparse
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from statistics import median

from forge_replay import (
    ARMS,
    CASES,
    LIVE,
    STEP,
    DATA,
    MAGIC,
    design,
    layouts,
    read_cbor,
    stake_root,
    validate_timing,
    header_fields,
    payment_block,
    read,
    write,
)
from readiness_report import percentile

CONTRASTS = (("enabled", "upstream"), ("enabled", "disabled"), ("disabled", "upstream"))


def metric(values):
    return dict(
        median=round(median(values), 9), minimum=min(values), maximum=max(values)
    )


def contrast(rows):
    """Pair by layout before summarizing. P99 differences are differences of ranks."""
    result = {}
    for candidate, control in CONTRASTS:
        deltas = {}
        for key in rows[0][control]:
            values = [round(r[candidate][key] - r[control][key], 8) for r in rows]
            deltas[key] = dict(**metric(values), paired=values)
            if key == "p99Ms":
                deltas[key]["misses"] = sum(v >= 1 for v in values)
        result[candidate + "Vs" + control.title()] = deltas
    return result


def latency(ms):
    return dict(
        firstMs=ms[0],
        p99Ms=percentile(ms, 0.99),
        afterFirstP99Ms=percentile(ms[1:], 0.99),
    )


def live_diagnostic():
    rounds = defaultdict(dict)
    slowest = dict.fromkeys(ARMS, 0)
    for row in read(LIVE / "runs.json"):
        i, arm = row["index"], row["arm"]
        samples = read_cbor(LIVE, f"{i}-{arm}")["samples"]
        ms = [r["forgeUs"] / 1000 for r in samples]
        if samples[0]["txs"] != 0 or len(ms) != 130:
            raise ValueError("live workload changed")
        rounds[i][arm] = latency(ms)
        slowest[arm] += ms[0] == max(ms)
    comparison = contrast(list(rounds.values()))
    published = read(LIVE / "summary.json")["comparisons"]
    for name, report in comparison.items():
        if report["p99Ms"]["paired"] != published[name]["forgeP99Us"]["paired"]:
            raise ValueError("live p99 differs from published comparison")
    return dict(
        rounds=list(rounds.values()), firstSlowest=slowest, comparisons=comparison
    )


def roster_roots(folder):
    rosters = read_cbor(folder, "rosters")
    weights = read(DATA / "weights.json")
    if (
        sorted(rosters["full"].values(), reverse=True) != weights
        or list(rosters["single"].values()) != [sum(weights)]
        or not rosters["single"].keys() <= rosters["full"].keys()
    ):
        raise ValueError("inconsistent genesis pool weights")
    return {k: stake_root(v) for k, v in rosters.items()}


def check_run(row, expected, commitments):
    prefix = int(row["case"] == "prefix")
    if row["commitments"] != (commitments if row["arm"] == "enabled" else []):
        raise ValueError("invalid commitment sequence")
    if row["bodies"] != expected:
        raise ValueError("payment layout changed")
    if len(row["timings"]) != 130 + prefix:
        raise ValueError("truncated schedule")
    for values in row["timings"]:
        validate_timing(values)
    times = row["timings"][prefix:]
    first = times[0]
    return dict(
        **latency([r[0] / 1e6 for r in times]),
        firstBytes=first[1],
        laterBytes=median([r[1] for r in times[1:]]),
    )


def by_size(layouts, groups):
    bins = defaultdict(list)
    for key, batches in layouts.items():
        group = groups[key]
        for i, batch in enumerate(batches):
            if i == 0:
                continue
            n = len(batch)
            label = (
                "0" if n == 0 else "1-9" if n < 10 else "10-99" if n < 100 else "100+"
            )
            on, off = [group[a]["timings"][i] for a in ("enabled", "upstream")]
            bins[label].append(((on[0] - off[0]) / 1000, on[1] - off[1]))
    return {
        k: dict(
            blocks=len(rows),
            medianUs=median(t for t, _ in rows),
            medianBytes=median(a for _, a in rows),
        )
        for k, rows in sorted(bins.items())
    }


def paging(row):
    before, after = row["before"], row["after"]
    if (
        len(before) != 2
        or len(after) != 2
        or any(type(x) is not int or x < 0 for x in before + after)
    ):
        raise ValueError("invalid system swap counters")
    if any(b < a for a, b in zip(before, after, strict=True)):
        raise ValueError("swap counters reset")
    return before != after


def report(folder):
    host = read(folder / "environment.json")
    if host["binaries"]["upstream"] == host["binaries"]["candidate"]:
        raise ValueError("aliased control binary")
    runs = read_cbor(folder, "runs")
    expected = list(design())
    if [(r["source"], r["case"], r["arm"]) for r in runs] != expected:
        raise ValueError("incomplete or reordered measurements")
    orders = layouts()
    roots = roster_roots(folder)
    report = dict(
        live=live_diagnostic(),
        layouts=list(orders),
        processes=len(runs),
        blocks=sum(len(r["timings"]) for r in runs),
        pagingRuns=0,
        cases={},
    )
    groups = {case: defaultdict(dict) for case in CASES}
    for row in runs:
        groups[row["case"]][row["source"]][row["arm"]] = row
        report["pagingRuns"] += paging(row)
    for case in CASES:
        details = []
        clean_pairs = 0
        misses = []
        stats = {
            arm: dict(
                firstWithGC=0,
                blocksWithGC=0,
                majorCollections=0,
                firstGcNs=[],
                p99WithGC=0,
            )
            for arm in ARMS
        }
        prefix = int(case == "prefix")
        for name, layout in orders.items():
            group = groups[case][name]
            if any(
                group["upstream"][k] != group["disabled"][k] for k in ("headers", "tip")
            ):
                raise ValueError("legacy signed chains diverged")
            batches = ([[]] if prefix else []) + layout
            stake = roots["single" if case == "single" else "full"]
            decoded = [payment_block(b) for b in batches]
            bodies = sha256(b"".join(v[1][1] for v in decoded)).hexdigest()
            commitments = [
                header_fields(MAGIC, i * STEP, 0, ids, stake)[0]
                for i, (ids, _) in enumerate(decoded)
            ]
            data = {}
            ranks = {}
            for arm, row in group.items():
                data[arm] = check_run(row, bodies, commitments)
                samples = row["timings"][prefix:]
                stat = stats[arm]
                stat["firstWithGC"] += samples[0][2] > 0
                stat["firstGcNs"].append(samples[0][4])
                stat["blocksWithGC"] += sum(x[2] > 0 for x in samples)
                stat["majorCollections"] += sum(x[3] for x in samples)
                index, sample = sorted(enumerate(samples), key=lambda x: x[1][0])[-2]
                stat["p99WithGC"] += sample[2] > 0
                ranks[arm] = dict(
                    bodyIndex=index,
                    forgeNs=sample[0],
                    collections=sample[2],
                    paging=paging(row),
                )
            clean_pairs += not any(ranks[a]["paging"] for a in ("enabled", "upstream"))
            if ranks["enabled"]["forgeNs"] - ranks["upstream"]["forgeNs"] >= 1_000_000:
                misses.append(dict(layout=name, observations=ranks))
            details.append(data)
        report["cases"][case] = dict(
            comparisons=contrast(details),
            gc=stats,
            measurements=details,
            pairsWithoutPaging=clean_pairs,
            misses=misses,
        )
        if prefix:
            report["cases"][case]["prefixFirstMs"] = {
                arm: metric(
                    [g[arm]["timings"][0][0] / 1e6 for g in groups[case].values()]
                )
                for arm in ARMS
            }
    report["coldAfterFirstByTxCount"] = by_size(orders, groups["cold"])
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--export", action="store_true")
    args = parser.parse_args()
    summary = report(args.folder)
    target = args.folder / "summary.json"
    if args.export:
        write(target, summary)
    elif read(target) != summary:
        raise ValueError("retained forging report differs")
    print(
        f"Verified {summary['processes']} fixed schedules and {summary['blocks']} forging measurements."
    )
