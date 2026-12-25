"""Recompute the Linux comparisons and check the equal-height sync endpoints."""

import argparse
from pathlib import Path
from statistics import median

from isolation_report import network, report
from linux_trial import BLOCKS, REPEATS
from network_report import load, ROLES, sync_comparison
from readiness_report import change
from testnet import MODES, read, write


def environment(data, trace):
    modes = list(MODES.values())
    expected = [(0, m) for m in modes] + [(1, m) for m in reversed(modes)]
    if not trace:
        expected.append((None, "catchup"))
    order = [(i, m, s) for i, m in expected for s in ("before", "after")]
    samples = data["observations"]
    if data["trace"] != trace or order != [
        (r["trial"], r["mode"], r["stage"]) for r in samples
    ]:
        raise ValueError("incorrect trial order")
    for sample in samples:
        if sample["swapLimit"] != "0" or sample["swapBytes"]:
            raise ValueError("swap enabled")
    return {
        k: samples[-1][k] - samples[0][k]
        for k in ("pswpin", "pswpout", "nrThrottled", "throttledUs")
    }


def matched(samples, endpoints):
    # Each role sees both orders within a pair. Keep the pairs separate.
    sync_comparison(samples, 2, REPEATS)
    order = [
        (i, role, j, mode)
        for i in range(2)
        for role in ROLES[1:]
        for j in range(REPEATS)
        for mode in (("off", "on") if (i + j) % 2 == 0 else ("on", "off"))
    ]
    for row, key in zip(samples, order, strict=True):
        i, role, j, mode = key
        if (row["trial"], row["role"], row["repeat"], row["mode"]) != key:
            raise ValueError("unexpected sync order")
        if (
            (row["tip"], row["stakeRoot"], row["slot"]) != endpoints[i, mode]
            or row["blocks"] != BLOCKS + 2
            or row["peakRss"] <= 0
        ):
            raise ValueError("sync disagrees with measured chain")
    results = []
    for i in range(2):
        pair = {}
        for role in ROLES[1:]:
            group = [r for r in samples if r["trial"] == i and r["role"] == role]
            metrics = {}
            for mode in ("off", "on"):
                rows = [r for r in group if r["mode"] == mode]
                metrics[mode] = dict(
                    medianUs=median(r["elapsedUs"] for r in rows),
                    peakRss=max(r["peakRss"] for r in rows),
                )
            metrics["percent"] = {
                k: change(metrics["on"][k], metrics["off"][k]) for k in metrics["off"]
            }
            pair[role] = metrics
        results.append(pair)
    return results


def summarize(folder, trace):
    data = report(folder) if trace else network(folder, trace=False)
    data["counters"] = environment(read(folder / "environment.json"), trace)
    chains = read(folder / "chains.json")
    if len(chains) != 8 or len({c["txSequenceSha256"] for c in chains}) != 1:
        raise ValueError("unmatched transaction sequences")
    endpoints = {}
    databases = read(folder / "database.json")
    sizes = {(r["trial"], r["mode"], r["role"]): r["bytes"] for r in databases}
    if len(sizes) != 24 or len(databases) != 24:
        raise ValueError("missing or repeated database measurements")
    for c in chains:
        i, mode = c["trial"], c["mode"]
        label = f"{i}-{mode}"
        trial = data["trials"][label]
        rows = load(folder / f"{label}-samples.csv")
        if (
            [int(r["height"]) for r in rows] != list(range(BLOCKS + 2))
            or trial["transactions"] != 8919
            or c["stakeRoots"]["0"] == c["stakeRoots"]["2"]
        ):
            raise ValueError("unexpected chain or missing stake rotation")
        for role in ROLES:
            size = sizes[i, mode, role]
            if size.keys() != sizes[i, "off", role].keys() or sum(size.values()) != (
                trial["processes"][role]["dbBytes"]
            ):
                raise ValueError("database groups or sizes differ")
        last = rows[-1]
        endpoints[i, mode] = c["tip"], c["stakeRoots"][last["epoch"]], int(last["slot"])
    if not trace:
        data["catchup"] = matched(read(folder / "catchup.json"), endpoints)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--trace", action="store_true")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    result = summarize(args.folder, args.trace)
    path = args.folder / "summary.json"
    if args.write:
        write(path, result)
    elif read(path) != result:
        raise ValueError("published Linux measurements differ")
    else:
        print("Verified the Linux summary against the exported measurements.")
