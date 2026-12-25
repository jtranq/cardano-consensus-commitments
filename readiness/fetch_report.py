"""Check the receiver timeline against the signed workload and its control runs."""

import argparse
from bisect import bisect_right
from pathlib import Path
from statistics import median

from fork_report import overlap
from long_sync import read_cbor, sync_order
from readiness_report import percentile
from scheduled_report import bounds
from sync_diagnostics import contrast
from wan_long_report import cold, read, write


def requests(batches, arrivals):
    issued = []
    outstanding = []
    delays = []
    completed = []
    for lo, hi, request, start, done in batches:
        if (
            lo != len(issued)
            or not lo <= hi < len(arrivals)
            or not 0 <= request <= start <= arrivals[lo] <= arrivals[hi] <= done
            or (issued and request < issued[-1])
            or (completed and start < completed[-1])
        ):
            raise ValueError("invalid BlockFetch batch")
        # Equal timestamps can occur when multiple messages share a write.
        outstanding.append(1 + len(completed) - bisect_right(completed, request))
        completed.append(done)
        issued.extend([request] * (hi - lo + 1))
        delays.append(start - request)
    if len(issued) != len(arrivals):
        raise ValueError("missing request")
    return issued, outstanding, delays


def breakdown(trace, candidates):
    arrivals = trace["arrivals"]
    gc = trace["gc"]
    starts = [a for a, _ in gc]
    if (
        not candidates
        or not candidates[-1]
        or len(arrivals) != len(candidates)
        or arrivals != sorted(arrivals)
        or not gc
        or any(a > b or (i and a < gc[i - 1][1]) for i, (a, b) in enumerate(gc))
    ):
        raise ValueError("bad receiver timeline")
    issued, outstanding, delays = requests(trace["batches"], arrivals)
    before = waiting = ready = unknown = previous = 0
    gc_ready = 0
    ledger, queue, transit = [], [], []
    incomplete = False
    for request, arrival, push, valid in zip(
        issued, arrivals, trace["push"], candidates, strict=True
    ):
        if push is not None and push < arrival:
            raise ValueError("ledger push before arrival")
        if valid is None:
            incomplete = True
            continue
        if valid < max(arrival, previous) or (push is not None and valid < push):
            raise ValueError("out-of-order validation")
        transit.append(valid - arrival)
        if push is not None:
            queue.append(push - arrival)
            ledger.append(valid - push)
        # Count only the part of a fetch not hidden by the preceding validation.
        # A missing candidate prevents assigning either side of that gap.
        if incomplete:
            unknown += valid - previous
            incomplete = False
        else:
            before += max(0, request - previous)
            waiting += max(0, arrival - max(previous, request))
            begin = max(previous, arrival)
            ready += valid - begin
            gc_ready += overlap(gc, starts, begin, valid)
        previous = valid
    if before + waiting + ready + unknown != candidates[-1] or not ledger:
        raise ValueError("incomplete timing partition")
    return dict(
        elapsedUs=previous,
        beforeRequestUs=before,
        waitingUs=waiting,
        readyUs=ready,
        unassignedUs=unknown,
        gcReadyUs=gc_ready,
        gcUs=overlap(gc, starts, 0, previous),
        missingPushes=trace["push"].count(None),
        missingCandidates=candidates.count(None),
        batches=len(delays),
        peakOutstanding=max(outstanding),
        batchResponseP99Us=percentile(delays, 0.99),
        queueP99Us=percentile(queue, 0.99),
        ledgerP99Us=percentile(ledger, 0.99),
        arrivalToValidP99Us=percentile(transit, 0.99),
    )


def comparison(rounds):
    totals = [
        contrast(**{k: v["elapsedUs"] for k, v in group.items()}) for group in rounds
    ]
    comparisons = {}
    for field in rounds[0]["off"]:
        on, off, repeat = [
            [r[key][field] for r in rounds] for key in ("on", "off", "repeat")
        ]
        diffs = [x - y for x, y in zip(on, off, strict=True)]
        comparisons[field] = dict(
            on=median(on),
            off=median(off),
            repeat=median(repeat),
            delta=bounds(diffs),
            paired=diffs,
            medianDeltaVsRepeat=median(x - y for x, y in zip(on, repeat, strict=True)),
            medianDeltaVsMean=median(
                x - (y + z) / 2 for x, y, z in zip(on, off, repeat, strict=True)
            ),
        )
    return dict(
        syncPct={
            k: bounds([sample[k] for sample in totals])
            for k in ("primary", "alternate", "meanControl", "repeat")
        },
        atLeastOnePercent=sum(sample["primary"] >= 1 for sample in totals),
        aboveBoth=sum(sample["aboveBoth"] for sample in totals),
        belowBoth=sum(sample["belowBoth"] for sample in totals),
        measurements=comparisons,
        rounds=rounds,
    )


def check_recovery(record, peers):
    samples = record["failedPeerSamples"]
    if len(samples) < 2:
        raise ValueError("incomplete failure evidence")
    for k in ("utc", "candidates", "sent", "retransmitted"):
        values = [s[k] for s in samples]
        if sorted(values) != values:
            raise ValueError("nonmonotone tunnel observations")
    sent, retransmitted = (
        samples[-1][k] - samples[0][k] for k in ("sent", "retransmitted")
    )
    if not 0 <= retransmitted <= sent or not sent:
        raise ValueError("inconsistent tunnel counts")
    checks = record["afterUK"]
    available = any(
        p["bytes"] == 1024**2 and 0 < p["elapsedSeconds"] <= 3 for p in checks
    )
    if not checks or (peers > 24 and not available):
        raise ValueError("missing route recovery check")
    return dict(
        sampledRetransmissionPct=100 * retransmitted / sent, routeRecovered=available
    )


def report(folder):
    rows = read(folder / "attempts.json")
    recovery = (folder / "recovery.json").exists()
    data = cold(folder, recovery=recovery)
    if recovery:
        data["recovery"].update(
            check_recovery(read(folder / "recovery.json"), data["peers"])
        )
    groups = {role: [] for role in data["links"]}
    plan = list(sync_order())
    attempts = (r for r in rows if r["outcome"] == "complete")
    for attempt, run in zip(attempts, read(folder / "runs.json"), strict=True):
        trial, role, mode = plan[attempt["index"]]
        if trial == len(groups[role]):
            groups[role].append({})
        name = f"{trial}-{role}-{mode}"
        trace = read_cbor(folder, name + "-fetch")
        result = breakdown(trace, read_cbor(folder, name))
        tcp = attempt["sourceTcp"]
        if not (
            0 <= tcp["retransmitted"] <= tcp["sent"]
            and tcp["sent"] >= run["link"]["bytes"] / 2
        ):
            raise ValueError("unexpected source socket counters")
        result.update(
            sentBytes=tcp["sent"],
            retransmittedBytes=tcp["retransmitted"],
            peakRssBytes=run["peakRss"],
        )
        groups[role][trial][mode] = result
    for role, rounds in groups.items():
        timing = comparison(rounds)
        timing["atLeastTwoPercentRss"] = sum(
            r["on"]["peakRssBytes"] * 100 >= r["off"]["peakRssBytes"] * 102
            for r in rounds
        )
        timing["atLeastOneMsValidation"] = sum(
            delta >= 1000 for delta in timing["measurements"]["ledgerP99Us"]["paired"]
        )
        data["links"][role]["timing"] = timing
    return data


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument("--write", action="store_true")
    args = cli.parse_args()
    summary = report(args.folder)
    path = args.folder / "summary.json"
    if args.write:
        write(path, summary)
    elif read(path) != summary:
        raise ValueError("inconsistent timing results")
    print("Verified network timelines for", summary["peers"], "peers.")
