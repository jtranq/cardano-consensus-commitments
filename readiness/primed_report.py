"""Audit the four-arm live trial and the work before the forging timer."""

import argparse
from pathlib import Path
from statistics import median

from integrated import ARMS, DEMAND, PRIMED_ORDER, SLOT
from integrated_report import (
    CONTRASTS,
    check_runs,
    compare,
    live_inputs,
    live_record,
    payments,
    percentile,
    read,
    read_cbor,
    verify_host,
    write,
)

LIVE = (*ARMS, "previous")
PAIRS = (*CONTRASTS, ("previous", "upstream"), ("enabled", "previous"))


def clock_metrics(samples, clock):
    # Genesis is zero. Startup usually finishes before zero. The first
    # scheduled slot varies with the leader lottery.
    opened = [clock[k] for k in ("setup", "ledgerOpen", "ledgerReady", "ready")]
    if (
        len(samples) != DEMAND + 2
        or samples[0]["txs"] != 0
        or clock["slotUs"] != round(SLOT * 1_000_000)
        or any(type(x) is not int for x in opened)
        or opened != sorted(opened)
    ):
        raise ValueError("incorrect workload or startup clock")
    setup, ledger_open, ledger_ready, ready = opened
    elapsed = []
    previous = ready
    for sample, (snapshot, forged) in zip(samples, clock["stamps"], strict=True):
        slot = clock["slotUs"] * sample["slot"]
        if (
            type(snapshot) is not int
            or type(forged) is not int
            or snapshot < max(slot, previous)
            or forged < snapshot
            or forged - snapshot != sample["forgeUs"]
        ):
            raise ValueError("invalid producer timestamps")
        elapsed.append(forged - slot)
        previous = forged
    first = samples[0]["forgeUs"]
    return dict(
        setupToDbOpenMs=(ready - setup) / 1000,
        ledgerOpenMs=(ledger_ready - ledger_open) / 1000,
        firstForgeMs=first / 1000,
        firstSlotToSnapshotMs=(elapsed[0] - first) / 1000,
        firstSlotToForgeMs=elapsed[0] / 1000,
        slotToForgeP99Ms=percentile(elapsed, 0.99) / 1000,
    )


def audit(folder):
    host = read(folder / "host.json")
    verify_host(host, "live", PRIMED_ORDER)
    binaries = host["binaries"]
    if set(binaries) != set(LIVE) or len(set(binaries.values())) != 3:
        raise ValueError("expected three distinct builds")
    plan = read_cbor(folder, "components")
    if (
        not plan["shared"]
        or plan["added"] != ["cardano-commitment-poc", "0.1.0.0", "lib", [], []]
        or plan["added"] in plan["shared"]
    ):
        raise ValueError("invalid shared components")
    runs = read(folder / "runs.json")
    check_runs(runs, PRIMED_ORDER)
    txs = payments(folder)
    records, observations, intervals, steal = [], [], [], []
    for row in runs:
        i, arm = row["index"], row["arm"]
        metrics, counts = live_record(folder, row, txs)
        records.append([i, arm, metrics])
        intervals.append(counts)
        raw = read_cbor(folder, f"{i}-{arm}")
        if len(observations) == i:
            observations.append({})
        observations[i][arm] = clock_metrics(raw["samples"], raw["clock"])
        a, b = row["before"], row["after"]
        steal.append(100 * (b["steal"] - a["steal"]) / (b["ticks"] - a["ticks"]))

    diagnostics = {}
    for treatment, base in PAIRS:
        deltas = {}
        for name in observations[0][base]:
            paired = [
                round(r[treatment][name] - r[base][name], 3) for r in observations
            ]
            deltas[name] = dict(paired=paired, median=median(paired))
        diagnostics[treatment + "Vs" + base.title()] = deltas
    return dict(
        rounds=len(PRIMED_ORDER),
        inputs=live_inputs(runs, LIVE),
        transactions=len(txs),
        measurements=records,
        coverage=intervals,
        guestStealPct=steal,
        comparisons=compare(records, PAIRS),
        producerTimings=observations,
        timingDifferences=diagnostics,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--export", action="store_true")
    args = parser.parse_args()
    result = audit(args.folder)
    path = args.folder / "summary.json"
    if args.export:
        write(path, result)
    elif read(path) != result:
        raise ValueError("published timings differ from the archived evidence")
    print(f"Checked {len(result['measurements'])} runs including every first block.")
