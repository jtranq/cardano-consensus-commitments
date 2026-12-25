"""Explore validation outliers without changing the full-sample comparisons."""

import argparse
import gzip
import json
from pathlib import Path

from network_report import load, ROLES, timing
from testnet import read


def same_inputs(off, on):
    # The chain audit checks a common sequence of transaction IDs. Equal
    # offsets and counts then select identical contiguous payment batches.
    offsets = [0, 0]
    matched = []
    for pair in zip(off, on, strict=True):
        a, b = pair
        if offsets[0] == offsets[1] and all(
            a[k] == b[k] for k in ("epoch", "height", "txs", "bodyBytes")
        ):
            matched.append(pair)
        for i, row in enumerate(pair):
            offsets[i] += int(row["txs"])
    metrics = {}
    for key in ["forgeUs", *(r + "ValidationUs" for r in ROLES)]:
        eligible = [(a, b) for a, b in matched if a[key] and b[key]]
        baseline, enabled = (timing(rows, key) for rows in zip(*eligible, strict=True))
        metrics[key] = dict(
            n=len(eligible),
            off=baseline["p99Us"],
            on=enabled["p99Us"],
            delta=enabled["p99Us"] - baseline["p99Us"],
        )
    return dict(blocks=len(matched), p99=metrics)


def outliers(raw):
    for slot, phase, start, end in raw["spans"]:
        if phase == "validate.ledger" or end - start < 1_000_000:
            continue
        # GC windows in the audited traces are ordered and disjoint.
        overlap = sum(max(0, min(end, b) - max(start, a)) for a, b in raw["gc"])
        yield dict(slot=slot, phase=phase, durationNs=end - start, gcOverlapNs=overlap)


def explore(folder):
    chains = read(folder / "chains.json")
    if len({c["txSequenceSha256"] for c in chains}) != 1:
        raise ValueError("different payment sequences")
    result = []
    for i in range(2):
        off, on = (load(folder / f"{i}-{m}-samples.csv") for m in ("off", "on"))
        pair = same_inputs(off, on)
        if read(folder / "environment.json")["trace"]:
            with gzip.open(folder / f"{i}-on-phases.json.gz") as f:
                raw = json.load(f)
            pair["longSpans"] = {r: list(outliers(raw[r])) for r in ROLES}
        result.append(pair)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    print(json.dumps(explore(args.folder), indent=2))
