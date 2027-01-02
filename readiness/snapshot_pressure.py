"""Check snapshot write intervals in full-size private stock and signed networks."""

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


def check(sample, summary, raw, settings, *, binary=pair.NODE_SHA256):
    """Live wall-clock intervals may overlap forging and validation. Do not sum them as CPU."""
    from datetime import datetime

    def seconds(when):
        return datetime.fromisoformat(when).timestamp()

    series = list(sustained.OBS.iter_unpack(raw))
    counts = b"".join(sustained.OBS.pack(r[0], 0, 0, r[3], 0, 0) for r in series)
    pair.require(summary["binary"] == binary and sha256(raw).hexdigest() == summary["adoptedSha256"]
                 and sha256(counts).hexdigest() == sample["countsSha256"] and sample["settings"] == settings,
                 "different snapshot workload")
    policy = sample["policy"]
    pair.require(policy and policy["intervalSlots"] == settings["SnapshotInterval"]
                 and policy["slotLengthSeconds"] == 0.01 and policy["rateLimitSeconds"] == 1
                 and policy["securityParam"] == run.K and policy["offsetSlots"] == 0
                 and policy["numOfDiskSnapshots"] == settings["NumOfDiskSnapshots"]
                 and policy["writeDelayMinSeconds"] == policy["writeDelayMaxSeconds"] == 0
                 and policy["intervalSeconds"] == settings["SnapshotInterval"] / 100,
                 "snapshot policy mismatch")
    if settings == DEFAULT:
        pair.require(policy and policy["mismatches"] == ["RateLimitExceedsInterval"], "missing warning")
    else:
        pair.require(settings == EPOCH and not policy["mismatches"], "unexpected warning")
    first, last = seconds(sample["first"]), seconds(sample["last"])
    closing = False
    previous, durations, writes = first, [], []
    for event in sample["edges"]:
        when = seconds(event["time"])
        pair.require(previous <= when <= last, "out-of-order snapshot event")
        edge = event["edge"]
        if closing:
            pair.require(type(edge) in (int, float) and edge > 0, "expected snapshot completion")
            durations.append(edge)
            writes.append((previous, when))
        else:
            pair.require(edge == "Starting", "expected snapshot start")
        previous = when
        closing = not closing
    recovered = sample["retries"]
    pair.require(durations and last > first and all(
        first <= seconds(r["time"]) <= last and 0 <= r["height"] < len(series)
        and series[r["height"]][3] > 0 for r in recovered)
        and [r["tx"] for r in recovered] == [r["tx"] for r in summary.get("slowSubmissions", [])],
        "missing completed snapshot or retry")
    # The adoption timestamp describes successful inclusion, not the rejected attempt.
    # Keep incomplete writes out of both the duration sum and this overlap calculation.
    overlaps = [i for row in recovered for i, (start, end) in enumerate(writes, 1)
                if start <= seconds(row["time"]) < end]
    return dict(completed=len(durations), outstanding=closing, elapsedSeconds=round(last-first, 3),
                completedSeconds=round(sum(durations), 3), medianSeconds=round(median(durations), 3),
                maxSeconds=round(max(durations), 3), slowRetries=len(recovered),
                completedWritesAtRetryAdoption=overlaps,
                gapsAtLeastFiveSeconds=sum(r[1] >= 500 for r in series[1:]))


def verify(summary, raw, sample, *, extended=False, build=None):
    """Retain a late restart as diagnostic evidence without counting it as recovery under load."""
    run.verify_demand(summary, run.FULL, extended=extended)
    observed = run.verify_adoptions(summary, raw, extended=extended)
    outage = summary["outage"]
    if build is None:
        pair.require(summary["tool"] == "stock" and summary["signedCommitments"] is False
                     and summary["plan"] is None, "unexpected signed network")
    else:
        pair.require(extended and summary["trafficAfterReopening"] is True,
                     "candidate requires the full extended restart exercise")
    pair.require(summary["epochLength"] == 14000
                 and 0 < outage["before"] <= outage["stopped"] < outage["offline"] <= outage["opened"]
                 and outage["stopped"] >= sustained.STOP
                 and outage["offline"] - outage["stopped"] >= sustained.MIN_OFFLINE
                 and outage["offline"] < len(observed) <= outage["after"] + 1
                 and observed[outage["stopped"]][0]//14000 < observed[outage["offline"]][0]//14000,
                 "missing diagnostic boundary")
    post = observed[outage["opened"]+1:]
    pair.require(summary["offlineDemand"] == sustained.describe(
        observed[outage["stopped"]+1:outage["offline"]+1])
        and summary["postRestartDemand"] == (sustained.describe(post) if post else None)
        and summary["trafficAfterReopening"] is any(r[5] for r in post),
        "incorrect restart coverage")
    if summary["trafficAfterReopening"]:
        run.verify(summary, build, run.FULL, extended=extended)
    return check(sample, summary, raw, EPOCH, binary=build["binary"] if build else pair.NODE_SHA256)


def diagnostic(folder, *, create=False, extended=False, suite=None):
    signed = suite is not None
    data, archive = pair.load_trial(folder, signed, suite, None)
    audit = sustained.Audit(extended=extended)
    summary = run.audit_chain(data, signed=signed, heap=run.HEAP, demand=audit, **run.FULL)
    summary.update(pair.check_peer(data, summary["perEpoch"], stop=sustained.STOP),
                   archive=archive, plan=data.get("plan"))
    outage = summary["outage"]
    post = audit.observed[outage["opened"]+1:]
    summary["offlineDemand"] = sustained.describe(audit.observed[outage["stopped"]+1:outage["offline"]+1])
    summary["postRestartDemand"] = sustained.describe(post) if post else None
    summary["trafficAfterReopening"] = any(r[5] for r in post)
    raw = b"".join(sustained.OBS.pack(*row) for row in audit.observed)
    summary["adoptedSha256"] = sha256(raw).hexdigest()
    trace = folder / "adopted.bin.zst"
    sample = data["snapshotTrace"]
    if create:
        write(folder / "snapshots.json", sample)
        trace.write_bytes(zstandard.ZstdCompressor().compress(raw))
    pair.require(read(folder / "snapshots.json") == sample
                 and zstandard.ZstdDecompressor().decompress(trace.read_bytes()) == raw,
                 "changed snapshot observations")
    result = verify(summary, raw, sample, extended=extended, build=run.candidate(suite) if signed else None)
    run.receipt(folder, summary, create)
    print("Completed observations", result)
    print("Included scripts after relay reopened", summary["trafficAfterReopening"])
    if signed:
        print("Producer snapshot events", json.dumps(sample, separators=(",", ":")))
    return summary


def compare():
    folder = sustained.HISTORY.parent / "sustained"
    reports = {}
    for name in ("stock", "sensitivity", "extended", "signed-extended"):
        sample = read(folder / (name + "-snapshots.json"))
        summary = read(folder / (name + ".json"))
        raw = zstandard.ZstdDecompressor().decompress((folder / (name + ".bin.zst")).read_bytes())
        if name == "stock":
            run.verify(summary, None, run.FULL)
            run.verify_trace(summary, raw)
            reports[name] = check(sample, summary, raw, DEFAULT)
        else:
            build = read(run.COMBINED)["manifest"]["tools"]["build"]["candidate"] if name == "signed-extended" else None
            reports[name] = verify(summary, raw, sample, extended=name != "sensitivity", build=build)
        reports[name].update(blocks=summary["blocks"], demand=summary["transactions"],
                             scriptsAfterRestart=summary.get("trafficAfterReopening", True))
    return reports


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, nargs="?")
    parser.add_argument("--compare", action="store_true", help="recompute retained stock and signed observations")
    parser.add_argument("--extended", action="store_true", help="select an 8,192-row window")
    parser.add_argument("--suite", type=Path, help="require a signed extended run on the combined build")
    parser.add_argument("--run", type=Path, nargs=2, metavar=("NODE", "CLI"))
    args = parser.parse_args()
    folder = args.output
    if args.suite and not args.extended:
        parser.error("--suite requires --extended")
    if args.compare and not (folder or args.run or args.extended or args.suite):
        print(json.dumps(compare(), indent=2))
        return
    if not folder or args.compare:
        parser.error("choose either --compare or an output directory")
    if args.run:
        node, cli = (p.resolve() for p in args.run)
        if args.suite:
            pair.require(pair.identity(node, cli, True) == run.candidate(args.suite), "different node")
        folder.mkdir(parents=True)
        with TemporaryDirectory() as tmp:
            data = pair.trial(node, cli, Path(tmp), args.suite is not None,
                              rows=sustained.selection(extended=args.extended)[0], epoch_snapshots=True)
        with gzip.GzipFile(folder / "network.cbor.gz", "wb", compresslevel=1, mtime=0) as f:
            cbor2.dump(data, f)
        del data
    diagnostic(folder, create=bool(args.run), extended=args.extended, suite=args.suite)


if __name__ == "__main__":
    main()
