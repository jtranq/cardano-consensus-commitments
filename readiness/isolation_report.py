"""Check the four diagnostic networks and summarize their phase measurements."""

import argparse
from collections import defaultdict
import gzip
import json
from pathlib import Path
from statistics import median

from network_report import describe, load, ROLES, delta
from readiness_report import percentile
from testnet import MODES


def pool_costs(folder):
    expected = {r["epoch"]: r["stakeRoot"] for r in load(folder.parent / "0-on.csv")}
    data = load(folder / "pools.csv")
    modes = ["PoolTree", "PoolRoot"]
    rounds = len(data) // (2 * len(expected))
    if len(expected) != 30 or not rounds:
        raise ValueError("incomplete stake window")
    order = [
        (str(i), mode, epoch)
        for i in range(rounds)
        for mode in (modes if i % 2 == 0 else reversed(modes))
        for epoch in expected
    ]
    for row, key in zip(data, order, strict=True):
        if (row["trial"], row["mode"], row["epoch"]) != key or row["root"] != expected[key[2]]:
            raise ValueError("unexpected stake root or measurement order")
        if min(int(row[k]) for k in ("ns", "allocatedBytes")) <= 0:
            raise ValueError("invalid resource sample")
    costs = {}
    for mode in modes:
        samples = [s for s in data if s["mode"] == mode]
        costs[mode] = dict(
            measurements=len(samples),
            medianNs=median(int(s["ns"]) for s in samples),
            medianAllocatedBytes=median(int(s["allocatedBytes"]) for s in samples),
        )
    return costs


def profile(raw, samples, resource):
    by_phase = defaultdict(list)
    first = {}
    slots = set()
    for row in samples:
        slot = int(row["slot"])
        first.setdefault(int(row["epoch"]), slot)
        slots.add(slot)
    if len(samples) != len(slots):
        raise ValueError("duplicate block slot")
    windows = raw["gc"]
    if any(a > b or (i and a <= windows[i - 1][1]) for i, (a, b) in enumerate(windows)):
        raise ValueError("invalid GC windows")
    if len(windows) != int(resource["gcWindows"]) or sum(b - a for a, b in windows) != int(
        resource["gcNs"]
    ):
        raise ValueError("GC measurement differs")
    for slot, phase, start, end in raw["spans"]:
        if slot not in slots or start > end:
            raise ValueError("unknown slot or negative span")
        by_phase[phase].append((slot, start, end))
    for phase, column in (
        ("validate.hit", "stakeHits"),
        ("validate.miss", "stakeMisses"),
        ("prepare.complete", "prepared"),
        ("prepare.partial", "partial"),
    ):
        if len(by_phase.get(phase, [])) != int(resource[column]):
            raise ValueError("cache measurement differs")
    mode = resource["mode"]
    prefixes = ["validate", "forge"] if resource["role"] == "producer" else ["validate"]
    for prefix in prefixes:
        for parts, needed in [
            (["tx"], mode in ("tx", "on")),
            (["hit", "miss"], mode in ("stake", "on")),
            (["combine"], mode != "off"),
        ]:
            observed = {x[0] for part in parts for x in by_phase.get(prefix + "." + part, [])}
            if observed != (slots if needed else set()):
                raise ValueError(f"incomplete {prefix} {parts} in {mode}")
    if {x[0] for x in by_phase["validate.ledger"]} != slots:
        raise ValueError("missing ledger phases")
    phases = {}
    for phase, events in sorted(by_phase.items()):
        values = [b - a for _, a, b in events]
        phases[phase] = dict(
            count=len(values),
            totalNs=sum(values),
            medianNs=median(values),
            p99Ns=percentile(values, 0.99),
            maxNs=max(values),
            gcOverlap=sum(
                any(start < b and end > a for a, b in windows) for _, start, end in events
            ),
        )
    # Sum the actual marked intervals per slot before taking the percentile.
    # Summing per-phase p99 values would combine different blocks.
    per_slot = {slot: 0 for slot in slots}
    for phase, events in by_phase.items():
        if phase.startswith("prepare.") or phase in {
            "validate.tx",
            "validate.combine",
            "validate.hit",
            "validate.miss",
        }:
            for slot, start, end in events:
                per_slot[slot] += end - start
    misses = {x[0] for x in by_phase.get("validate.miss", [])}
    forge_misses = {x[0] for x in by_phase.get("forge.miss", [])}
    return dict(
        phases=phases,
        firstForgeCacheMissEpochs=[e for e, s in first.items() if s in forge_misses],
        markedValidationP99Ns=percentile(list(per_slot.values()), 0.99),
        markedValidationMaxNs=max(per_slot.values()),
        markedValidationAtLeast1ms=sum(v >= 1_000_000 for v in per_slot.values()),
        firstBlockCacheMissEpochs=[e for e, s in first.items() if s in misses],
        gcNs=int(resource["gcNs"]),
        allocatedBytes=int(resource["allocatedBytes"]),
    )


def network(folder, *, trace):
    trials = {}
    chains = json.loads((folder / "chains.json").read_text())
    for chain in chains:
        mode, index = chain["mode"], chain["trial"]
        label = f"{index}-{mode}"
        if label in trials or mode not in MODES.values():
            raise ValueError("duplicate or unknown trial")
        samples = load(folder / f"{label}-samples.csv")
        resources = load(folder / f"{label}-resources.csv")
        if len(samples) != chain["measuredBlocks"] or [r["role"] for r in resources] != list(ROLES):
            raise ValueError("incomplete trial")
        if any(r["mode"] != mode or int(r["trial"]) != index for r in samples + resources):
            raise ValueError("mismatched mode")
        if bool(chain["commitmentSequenceSha256"]) != (mode != "off"):
            raise ValueError("wrong commitment mode")
        trial = describe(samples, resources)
        if trace:
            raw = json.loads(gzip.decompress((folder / f"{label}-phases.json.gz").read_bytes()))
            trial["diagnostics"] = {
                r["role"]: profile(raw[r["role"]], samples, r) for r in resources
            }
        elif any("stakeHits" in r for r in resources):
            raise ValueError("unexpected phase data in plain run")
        first = {}
        for row in samples:
            first.setdefault(row["epoch"], int(row["forgeUs"]))
        trial["firstForgeUs"] = first
        trials[label] = trial
    order = [f"{i}-{m}" for i in range(len(trials) // 4) for m in MODES.values()]
    if (
        not trials
        or list(trials) != order
        or len({(t["blocks"], t["transactions"]) for t in trials.values()}) != 1
    ):
        raise ValueError("missing controls or unmatched demand")
    comparisons = [
        {
            mode: delta(trials[f"{i}-{mode}"], trials[f"{i}-off"])
            for mode in MODES.values()
            if mode != "off"
        }
        for i in range(len(trials) // 4)
    ]
    return dict(trials=trials, comparisons=comparisons)


def report(folder):
    return dict(cold=pool_costs(folder), **network(folder, trace=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    result = report(args.folder)
    path = args.folder / "summary.json"
    if args.write:
        path.write_text(json.dumps(result, indent=2) + "\n")
    elif json.loads(path.read_text()) != result:
        raise ValueError("published diagnostics differ")
    else:
        print("Verified the pool measurements and all four diagnostic configurations.")
