"""Rebuild signed-block inputs and audit the matched validation comparisons."""

import argparse
from collections import Counter, defaultdict
from pathlib import Path
import re
from statistics import median

import cbor2

from fork_runner import check_environment
from readiness_report import percentile
from relay_replay import (
    LIMIT,
    LIVE,
    MODE,
    ORIGINAL_WINDOW,
    PRIMARY,
    PRIMED_ORDER,
    TRACE,
    cases,
    frames,
    read,
    read_cbor,
    schedule_digest,
    verify_configs,
    write,
)

MS = 1_000_000
PAIRS = (
    ("enabled", "upstream"),
    ("repeat", "upstream"),
    ("disabled", "upstream"),
    ("enabled", "disabled"),
)
PHASES = (
    "wholeNs",
    "gcNs",
    "ledgerNs",
    "rewardNs",
    "txNs",
    "activeNs",
    "combineNs",
    "prepareNs",
    "markedNs",
    "markedGcNs",
)


def summary(values):
    return dict(
        count=len(values),
        median=median(values),
        minimum=min(values),
        maximum=max(values),
        atLeast1ms=sum(v >= MS for v in values),
    )


def compare(layouts):
    out = {}
    for a, b in PAIRS:
        rows = [
            [pair[a]["p99Ns"] - pair[b]["p99Ns"] for pair in runs] for runs in layouts
        ]
        values = [x for row in rows for x in row]
        paired = [(p[a], p[b]) for runs in layouts for p in runs]
        changes = [x["threadBytes"] - y["threadBytes"] for x, y in paired]
        misses = [(x, y) for x, y in paired if x["p99Ns"] - y["p99Ns"] >= MS]
        out[a + "Vs" + b.title()] = dict(
            validationThreadBytes=dict(
                minimum=min(changes),
                maximum=max(changes),
                median=median(changes),
                medianPercent=median(
                    100 * (x["threadBytes"] / y["threadBytes"] - 1) for x, y in paired
                ),
            ),
            missesWith1msGc=sum(x["p99GcNs"] >= MS for x, y in misses),
            missesWith1msMoreGc=sum(
                x["p99GcNs"] - y["p99GcNs"] >= MS for x, y in misses
            ),
            differentHeights=sum(x["p99Height"] != y["p99Height"] for x, y in paired),
            differencesNs=rows,
            passes=summary(values),
            byLayout=summary([median(row) for row in rows]),
        )
    return out


def original():
    # In the live records crossing the deadline is observable. The reward
    # pulser state and GC overlap require the separate instrumented builds.
    comparisons = []
    top = Counter()
    for i, order in enumerate(PRIMED_ORDER):
        arms = {}
        for arm in order:
            d = read_cbor(LIVE, f"{i}-{arm}")
            samples = d["samples"]
            first = next(
                (j for j, s in enumerate(samples) if s["slot"] > 2 * ORIGINAL_WINDOW),
                None,
            )
            bodies = [cbor2.loads(h)[0][7] for h in d["headers"]]
            tails = {}
            for role in ("relay", "edge"):
                key = role + "ValidationUs"
                ranked = sorted(
                    range(len(samples)), key=lambda j: samples[j][key], reverse=True
                )
                j = ranked[1]
                tails[role] = dict(
                    height=j,
                    slot=samples[j]["slot"],
                    txs=samples[j]["txs"],
                    p99Us=samples[j][key],
                )
                if first is not None:
                    top[ranked.index(first) + 1] += 1
            arms[arm] = (first, bodies, tails)
        a, b = arms["enabled"], arms["upstream"]
        comparisons.append(
            dict(
                matchingBodies=sum(x == y for x, y in zip(a[1], b[1], strict=True)),
                enabledFirstAfter=a[0],
                upstreamFirstAfter=b[0],
                routes={
                    role: dict(
                        enabled=a[2][role],
                        upstream=b[2][role],
                        deltaUs=a[2][role]["p99Us"] - b[2][role]["p99Us"],
                        sameBody=a[1][a[2][role]["height"]]
                        == b[1][b[2][role]["height"]],
                    )
                    for role in ("relay", "edge")
                },
            )
        )
    return dict(
        firstAfterDeadlineRanks={str(k): v for k, v in sorted(top.items())},
        rounds=comparisons,
    )


def verify_builds(folder):
    host = read(folder / "host.json")
    check_environment(host["placement"])
    builds = host["binaries"]
    source = [v for v in (host["cli"], host["archived"]) if v is not None]
    if (
        host["os"] != "Linux"
        or host["placement"]["swapKiB"]
        or len(source) != 1
        or set(builds) != {"candidate", "stock", "trace"}
        or len(set(builds.values())) != 3
        or not all(re.fullmatch("[a-f0-9]{64}", n) for n in [*source, *builds.values()])
    ):
        raise ValueError("invalid Linux comparison")
    plan = read_cbor(folder, "components")
    shared, added = plan["shared"], plan["added"]
    expected = []
    for name, version, component, enabled, disabled in [*shared, added]:
        if name == "cardano-ledger-shelley":
            enabled = sorted([*enabled, "reward-trace"])
        expected.append([name, version, component, enabled, disabled])
    if (
        not shared
        or added != ["cardano-commitment-poc", "0.1.0.0", "lib", [], []]
        or added in shared
        or sorted(expected) != plan["trace"]
        or plan["toolchain"]["os"] != "linux"
        or not any(
            name == "cardano-ledger-shelley"
            and comp == "lib"
            and "reward-trace" in flags
            for name, _, comp, flags, _ in plan["trace"]
        )
    ):
        raise ValueError("unmatched builds")
    return len(shared)


def check_run(r, expected, key, previous):
    build, label = expected
    before, after = r["before"], r["after"]
    if (
        r["build"] != build
        or r["label"] != label
        or r["mode"] != MODE.get(label, label)
        or r["schedule"] != key
        or r["start"] <= previous
        or not 0 < r["elapsedNs"] <= r["end"] - r["start"]
        or r["marks"][0][0] < 0
        or not 0 < r["marks"][-1][0] <= r["elapsedNs"]
        or any(a < 0 or b > r["elapsedNs"] for a, b in r["gc"])
        or any(x["swapKiB"] for x in (before, after))
        or any(before[k] != after[k] for k in ("pswpin", "pswpout"))
        or not 0 <= after["steal"] - before["steal"] <= after["ticks"] - before["ticks"]
    ):
        raise ValueError("wrong trial, input, clock or guest counters")
    return after["steal"] - before["steal"], after["ticks"] - before["ticks"]


def stats(rows):
    indices = sorted(range(len(rows)), key=lambda j: rows[j]["wholeNs"], reverse=True)
    tail = rows[indices[1]]
    return dict(
        p99Ns=tail["wholeNs"],
        p99Height=indices[1],
        p99Slot=tail["slot"],
        p99GcNs=tail["gcNs"],
        p99ThreadBytes=tail["threadBytes"],
        threadBytes=sum(r["threadBytes"] for r in rows),
        gcNs=sum(r["gcNs"] for r in rows),
        maxNs=rows[indices[0]]["wholeNs"],
    )


def diagnostic(rows, phases, plan):
    forced = [j for j, row in enumerate(rows) if row["forced"]]
    first = next((j for j, (s, _) in enumerate(plan) if s > LIMIT), None)
    if forced and forced != [first]:
        raise ValueError("forced completion outside the first late block")
    rank = sorted(range(len(rows)), key=lambda j: rows[j]["wholeNs"], reverse=True)
    return dict(
        **stats(rows),
        markedP99Ns=percentile([r["markedNs"] for r in rows], 0.99),
        forcedHeight=forced[0] if forced else None,
        firstLateRank=rank.index(first) + 1 if first is not None else None,
        rewardNs=sum(r["rewardNs"] for r in rows),
        markers=dict(Counter(p[3] for p in phases)),
    )


def details(samples):
    return {
        k: dict(
            p50=median(v),
            p99=percentile(v, 0.99),
            maximum=max(v),
            atLeast1ms=sum(x >= MS for x in v),
        )
        for k in PHASES
        if (v := [s[k] for s in samples])
    }


def tails(layouts):
    result = {}
    for a in PRIMARY:
        allruns = [r[a] for layout in layouts for r in layout]
        result[a] = dict(
            p99Ns=median(r["p99Ns"] for r in allruns),
            tailWith1msGc=sum(r["p99GcNs"] >= MS for r in allruns),
            tailHalfGc=sum(2 * r["p99GcNs"] >= r["p99Ns"] for r in allruns),
            threadBytes=median(r["threadBytes"] for r in allruns),
        )
    return result


def intervention(inputs):
    result = []
    for i in range(len(PRIMED_ORDER)):
        a, b = inputs[f"{i}-deadline"], inputs[f"{i}-late"]
        if a[0] != b[0]:
            raise ValueError("different signed prefix at the deadline")
        result.append(
            {
                mode: dict(
                    at=a[1][mode],
                    after=b[1][mode],
                    differenceNs=b[1][mode]["wholeNs"] - a[1][mode]["wholeNs"],
                )
                for mode in ("off", "on")
            }
        )
    return result


def audit(folder):
    shared = verify_builds(folder)
    files = read_cbor(folder, "configs")
    stake = verify_configs(files)
    timeline = steal = ticks = processes = intervals = 0
    primary, diagnostics, cutoffs = {}, {}, {}
    samples = defaultdict(list)
    producer = None
    for name, plan, order in cases():
        data = read_cbor(folder, name)
        headers = data["headers"]
        cutoff = len(order) == 2
        if set(headers) != ({"on", "off"} if cutoff else set(TRACE)):
            raise ValueError("unexpected signed chains")
        for chain in headers.values():
            for raw in chain:
                issuer = cbor2.loads(raw)[0][3:5]
                if producer is not None and producer != issuer:
                    raise ValueError("changed producer or VRF key")
                producer = issuer
        keys = {
            mode: schedule_digest(files, plan, mode, signed, stake)
            for mode, signed in headers.items()
        }
        if cutoff:
            cutoffs[name] = ({k: v[:-1] for k, v in headers.items()}, {})
        else:
            primary[name] = [{} for _ in range(4)]
            diagnostics[name] = {}
        for j, (r, expected) in enumerate(zip(data["runs"], order, strict=True)):
            mode = r["mode"]
            s, t = check_run(r, expected, keys[mode], timeline)
            steal += s
            ticks += t
            timeline = r["end"]
            detailed = expected[0] == "trace"
            rows = frames(r, plan, mode, detailed)
            intervals += len(rows)
            processes += 1
            if detailed:
                metrics = diagnostic(rows, r["phases"], plan)
                if cutoff:
                    cutoffs[name][1][mode] = rows[-1]
                else:
                    diagnostics[name][mode] = metrics
                    samples[mode].extend(rows)
            else:
                primary[name][j // 4][r["label"]] = stats(rows)
    layouts = list(primary.values())
    diagnostics_summary = {}
    for mode, values in samples.items():
        entries = [d[mode] for d in diagnostics.values()]
        diagnostics_summary[mode] = dict(
            timingsNs=details(values),
            withoutOverlappingGc=summary(
                [r["markedNs"] for r in values if not r["markedGcNs"]]
            ),
            forcedDurationsNs=[r["rewardNs"] for r in values if r["forced"]],
            pairedThreadBytes=[
                d[mode]["threadBytes"] - d["off"]["threadBytes"]
                for d in diagnostics.values()
            ],
            forceCount=sum(bool(s["forced"]) for s in values),
            forceTopTwo=sum(
                r["firstLateRank"] in (1, 2) and r["forcedHeight"] is not None
                for r in entries
            ),
            markerCounts=dict(sum((Counter(e["markers"]) for e in entries), Counter())),
            marked1msWithGc=sum(
                r["markedNs"] >= MS and r["markedGcNs"] > 0 for r in values
            ),
            medianAddedP99Ns=median(
                d[mode]["p99Ns"] - d["off"]["p99Ns"] for d in diagnostics.values()
            ),
        )
    return dict(
        shared=shared,
        processes=processes,
        intervals=intervals,
        guestStealPct=100 * steal / ticks,
        live=original(),
        order=list(primary),
        comparisons=compare(layouts),
        tails=tails(layouts),
        diagnostic=diagnostics_summary,
        deadline=intervention(cutoffs),
        primary=primary,
        traces=diagnostics,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--export", action="store_true")
    args = parser.parse_args()
    report = audit(args.folder)
    output = args.folder / "summary.json"
    if args.export:
        write(output, report)
    if read(output) != report:
        raise ValueError("changed relay summary")
    print(
        "Verified",
        report["processes"],
        "runs and",
        report["intervals"],
        "validation intervals",
    )
