"""Change only the snapshot interval setting in a fresh stock pair and count completed writes."""

import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median
from tempfile import TemporaryDirectory

import cbor2
import zstandard

import sustained
from cluster import events, read, write
import v2_pair as pair
import v2_sustained as run

DEFAULT = dict(SnapshotInterval=40, RateLimit=1, NumOfDiskSnapshots=2, MinDelay=0, MaxDelay=0)
EPOCH = dict(DEFAULT, SnapshotInterval=14000)


def extract(log, record, settings):
    """Keep only public timing fields through the last observed adoption."""
    policy, edges, recovered = None, [], []
    retries = {row["tx"] for row in record.get("slowSubmissions", [])}
    series = sha256()
    height = -1
    for event in events(log):
        data = event["data"]
        kind = data.get("kind")
        when = event["at"]
        if kind == "ConfiguredSnapshotPolicy":
            policy = data
        elif kind == "TookSnapshot":
            edges.append(dict(time=when, edge=data["enclosedTime"]["edge"]))
        elif kind == "TraceAdoptedBlock":
            height += 1
            if not height:
                start = when
            series.update(sustained.OBS.pack(data["slot"], 0, 0, len(data["txIds"]), 0, 0))
            if retries:
                for key in re.findall(r'SafeHash "([a-f0-9]+)"', str(data["txIds"])):
                    if key in retries:
                        recovered.append(dict(tx=key, height=height, time=when))
            if height+1 == len(record["chain"]):
                return dict(settings=settings, policy=policy, edges=edges, first=start,
                            last=when, countsSha256=series.hexdigest(), retries=recovered)
    raise ValueError("incomplete producer events")


def check(sample, summary, raw, settings):
    """Live wall-clock intervals may overlap forging and validation. Do not sum them as CPU."""
    from datetime import datetime

    def seconds(when):
        return datetime.fromisoformat(when).timestamp()

    series = list(sustained.OBS.iter_unpack(raw))
    counts = b"".join(sustained.OBS.pack(r[0], 0, 0, r[3], 0, 0) for r in series)
    pair.require(summary["binary"] == pair.NODE_SHA256 and sha256(raw).hexdigest() == summary["adoptedSha256"]
                 and sha256(counts).hexdigest() == sample["countsSha256"] and sample["settings"] == settings,
                 "different snapshot workload")
    policy = sample["policy"]
    if policy is not None:
        pair.require(policy["intervalSlots"] == settings["SnapshotInterval"]
                     and policy["slotLengthSeconds"] == 0.01 and policy["rateLimitSeconds"] == 1
                     and policy["intervalSeconds"] == settings["SnapshotInterval"] / 100,
                     "snapshot policy mismatch")
    if settings == DEFAULT:
        pair.require(policy and policy["mismatches"] == ["RateLimitExceedsInterval"], "missing warning")
    else:
        pair.require(settings == EPOCH and (not policy or not policy["mismatches"]), "unexpected warning")
    first, last = seconds(sample["first"]), seconds(sample["last"])
    closing = False
    previous, durations = first, []
    for event in sample["edges"]:
        when = seconds(event["time"])
        pair.require(previous <= when <= last, "out-of-order snapshot event")
        edge = event["edge"]
        if closing:
            pair.require(type(edge) in (int, float) and edge > 0, "expected snapshot completion")
            durations.append(edge)
        else:
            pair.require(edge == "Starting", "expected snapshot start")
        previous = when
        closing = not closing
    recovered = sample["retries"]
    pair.require(durations and last > first and all(
        first <= seconds(r["time"]) <= last and series[r["height"]][3] > 0 for r in recovered)
        and [r["tx"] for r in recovered] == [r["tx"] for r in summary.get("slowSubmissions", [])],
        "missing completed snapshot or retry")
    return dict(completed=len(durations), outstanding=closing, elapsedSeconds=round(last-first, 3),
                completedSeconds=round(sum(durations), 3), medianSeconds=round(median(durations), 3),
                maxSeconds=round(max(durations), 3), slowRetries=len(recovered),
                gapsAtLeastFiveSeconds=sum(r[1] >= 500 for r in series[1:]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--run", type=Path, nargs=2, metavar=("NODE", "CLI"))
    args = parser.parse_args()
    folder = args.output
    if args.run:
        node, cli = (p.resolve() for p in args.run)
        folder.mkdir(parents=True)
        with TemporaryDirectory() as tmp:
            data = pair.trial(node, cli, Path(tmp), False, rows=sustained.window()[0], epoch_snapshots=True)
        with gzip.GzipFile(folder / "network.cbor.gz", "wb", compresslevel=1, mtime=0) as f:
            cbor2.dump(data, f)
        del data
    summary = run.report(folder, None, run.FULL, create=bool(args.run))
    run.receipt(folder, summary, bool(args.run))
    with gzip.open(folder / "network.cbor.gz") as f:
        sample = cbor2.load(f)["snapshotTrace"]
    if args.run:
        write(folder / "snapshots.json", sample)
    pair.require(read(folder / "snapshots.json") == sample, "changed snapshot observations")
    raw = zstandard.ZstdDecompressor().decompress((folder / "adopted.bin.zst").read_bytes())
    print("Completed observations", check(sample, summary, raw, EPOCH))


if __name__ == "__main__":
    main()
