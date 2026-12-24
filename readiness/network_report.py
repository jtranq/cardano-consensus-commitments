"""Aggregate private network timings without treating unobserved events as zero."""

import argparse
import csv
import json
from pathlib import Path
from statistics import median

from readiness_report import percentile, change

ROLES = ("producer", "relay", "edge")
MODES = ("on", "off")


def load(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def timing(data, key):
    values = [int(s[key]) for s in data if s[key] != ""]
    if not values or min(values) < 0:
        raise ValueError(f"invalid timing series {key}")
    return dict(
        observed=len(values),
        missing=len(data) - len(values),
        medianUs=median(values),
        p99Us=percentile(values, 0.99),
        maxUs=max(values),
    )


def describe(samples, resources):
    result = dict(
        blocks=len(samples),
        transactions=sum(int(r["txs"]) for r in samples),
        txP99=percentile([int(r["txs"]) for r in samples], 0.99),
        txMax=max(int(r["txs"]) for r in samples),
        bodyBytes=sum(int(r["bodyBytes"]) for r in samples),
        headerBytes=sum(int(r["headerBytes"]) for r in samples),
    )
    fields = ["forge", "adoption", "relay", "edge"] + [r + "Validation" for r in ROLES]
    result["timings"] = {key: timing(samples, key + "Us") for key in fields}
    result["processes"] = {}
    for role in ROLES:
        rows = [s for s in resources if s["role"] == role]
        if not rows:
            raise ValueError(f"missing resource records for {role}")
        result["processes"][role] = {
            key: max(int(r[key]) for r in rows)
            for key in ("peakRss", "maxResidencyBytes", "dbBytes")
        }
    return result


def delta(on, off):
    if on["transactions"] != off["transactions"] or on["blocks"] != off["blocks"]:
        raise ValueError("different workload sizes")
    return dict(
        headerBytesAdded=34 * on["blocks"],
        p99DeltaUs={
            key: value["p99Us"] - off["timings"][key]["p99Us"]
            for key, value in on["timings"].items()
        },
        peakRssPercent={
            role: change(on["processes"][role]["peakRss"], off["processes"][role]["peakRss"])
            for role in ROLES
        },
    )


def pairs(data):
    pair = {mode: describe(*data[mode]) for mode in MODES}
    pair["delta"] = delta(pair["on"], pair["off"])
    return pair


def sync_comparison(data, rounds, repeats):
    result = {}
    for role in ("relay", "edge"):
        group = [r for r in data if r["role"] == role]
        expected = {(i, j, m) for i in range(rounds) for j in range(repeats) for m in MODES}
        if {(r["trial"], r["repeat"], r["mode"]) for r in group} != expected or len(group) != len(
            expected
        ):
            raise ValueError("incomplete or duplicate synchronization measurements")
        result[role] = {}
        for mode in MODES:
            samples = [r for r in group if r["mode"] == mode]
            elapsed = [r["elapsedUs"] for r in samples]
            if min(elapsed) <= 0:
                raise ValueError("nonpositive sync time")
            result[role][mode] = dict(
                runs=len(samples),
                blocks=[r["blocks"] for r in samples],
                medianUs=median(elapsed),
                peakRss=max(r["peakRss"] for r in samples),
            )
        on, off = (result[role][mode] for mode in MODES)
        result[role]["delta"] = dict(
            medianTimePercent=change(on["medianUs"], off["medianUs"]),
            peakRssPercent=change(on["peakRss"], off["peakRss"]),
        )
    for i in range(rounds):
        for mode in MODES:
            tips = {
                (r["tip"], r["stakeRoot"]) for r in data if (r["trial"], r["mode"]) == (i, mode)
            }
            if len(tips) != 1:
                raise ValueError("fresh peers disagreed on tip or active stake")
    if len(data) != 4 * rounds * repeats:
        raise ValueError("unexpected sync measurements")
    return result


def report(folder, rounds, repeats):
    pooled = {m: ([], []) for m in MODES}
    results = []
    for i in range(rounds):
        trial = {}
        for m in MODES:
            samples, resources = (
                load(folder / f"{i}-{m}-{kind}.csv") for kind in ("samples", "resources")
            )
            trial[m] = samples, resources
            if (
                any((int(s["trial"]), s["mode"]) != (i, m) for s in samples + resources)
                or [int(s["height"]) for s in samples] != list(range(len(samples)))
                or sorted(s["role"] for s in resources) != sorted(ROLES)
            ):
                raise ValueError(f"inconsistent trial {i}-{m}")
            pooled[m][0].extend(samples)
            pooled[m][1].extend(resources)
        results.append(pairs(trial))
    summary = dict(trials=results, pooled=pairs(pooled))
    if repeats:
        measurements = json.loads((folder / "catchup.json").read_text())
        summary["catchup"] = sync_comparison(measurements, rounds, repeats)
        chains = json.loads((folder / "chains.json").read_text())
        frozen = {(r["trial"], r["mode"]): r for r in chains}
        for sample in measurements:
            chain = frozen[sample["trial"], sample["mode"]]
            if (sample["tip"], sample["blocks"]) != (chain["frozenTip"], chain["frozenBlocks"]) or (
                chain["frozenStakeRoot"] is not None
                and chain["frozenStakeRoot"] != sample["stakeRoot"]
            ):
                raise ValueError("synchronization disagrees with the retained chain")
    (folder / "network.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--repeats", type=int, default=2, help="zero to omit catch-up trials")
    args = parser.parse_args()
    if args.rounds < 1 or args.repeats < 0:
        parser.error("expected positive rounds and nonnegative repeats")
    report(args.folder, args.rounds, args.repeats)
