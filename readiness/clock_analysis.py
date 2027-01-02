"""Reproduce clock-site, workload alignment and reward-window diagnostics. No release bounds."""

import argparse
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import cbor2
import zstandard

import v2_clock as c
from election_trial import require
from restore_artifact import retrieve
from v2_candidate import unpack

CONTROL = (500, 700)
REPO = "jtranq/cardano-consensus-commitments"


def load(path):
    return cbor2.loads(zstandard.ZstdDecompressor().decompress(path.read_bytes()))


def archive(downloads=None, save=None):
    receipt = c.read(c.RETAINED / "evidence.json")
    raw, = receipt["archives"]
    require(receipt["conclusion"] == "success" and raw["name"] == "v2-node-clocks"
            and re.fullmatch(f"https://github.com/{REPO}/actions/runs/[0-9]+/job/[0-9]+", receipt["job"])
            and re.fullmatch("[0-9a-f]{40}", receipt["commit"])
            and receipt["summarySha256"] == c.digest(c.RETAINED / "summary.json")
            and receipt["seriesSha256"] == c.digest(c.RETAINED / "clocks.cbor.zst"),
            "unmatched clock receipt")
    if save is not None:
        save.mkdir()
        retrieve(REPO, str(raw["id"]), raw["digest"], save / "v2-node-clocks.zip")
        downloads = save
    if downloads is not None:
        with TemporaryDirectory() as tmp:
            unpack([raw], downloads, Path(tmp))
            path = Path(tmp) / raw["name"]
            require(c.digest(path / "summary.json") == receipt["summarySha256"]
                    and c.digest(path / "clocks.cbor.zst") == receipt["seriesSha256"],
                    "different archived clocks")
            c.restore(path)


def window(k):
    # ceiling(4*k/f) with f fixed at exactly 99/100 by the private generator.
    return (400*k + 98)//99


def timings(row):
    result = dict(utcFromLeader=row[5]-row[3], utcForge=row[5]-row[4],
                  utcRelayValidation=row[9]-row[8])
    if len(row) == 19:
        result.update(forge=row[12]-row[10], assemble=row[12]-row[11],
                      prepare=row[11]-row[10], relayValidation=row[18]-row[17])
    return result


def crossings(rows, offset):
    """First observed block strictly after the threshold in each represented epoch."""
    first = {}
    for index, row in enumerate(rows):
        epoch, slot = divmod(row[0], c.EPOCH)
        if slot > offset:
            first.setdefault(epoch, index)
    return list(first.values())


def profile(rows, security):
    observations = [timings(row) for row in rows]
    starts = crossings(rows, -1)[1:]
    force = crossings(rows, 2*window(security))
    ranks = {}
    for metric in observations[0]:
        descending = sorted(range(len(rows)), key=lambda i: -observations[i][metric])
        ranks[metric] = {i: rank for rank, i in enumerate(descending, 1)}

    def point(i):
        return dict(height=i, slot=rows[i][0], offset=rows[i][0] % c.EPOCH,
                    transactions=rows[i][2], ns=observations[i],
                    rankFromSlowest={k: rank[i] for k, rank in ranks.items()})

    result = dict(security=security, startAfter=window(security), forceAfter=2*window(security),
                  epochTransitions=list(map(point, starts)), firstAfterForce=list(map(point, force)),
                  slowestLeaderInterval=point(min(ranks["utcFromLeader"], key=ranks["utcFromLeader"].get)))
    if "forge" in ranks:
        top = [i for i, rank in ranks["forge"].items() if rank <= len(rows)//100 + 1]
        result.update(forgeTail=len(top),
                      minimumPreparationBasisPoints=min(10000*observations[i]["prepare"] //
                                                        observations[i]["forge"] for i in top))
    return result


def tx_ranges(rows):
    result, pos = {}, 0
    for row in rows:
        n = row[2]
        if n:
            result[pos, n] = timings(row)
        pos += n
    return result


def matched(stock, candidate):
    """After checking the complete ordered transaction sequences, locate shared nonempty groups."""
    a, b = tx_ranges(stock), tx_ranges(candidate)
    keys = sorted(set(a) & set(b))
    require(keys, "no exact payment groups in common")
    result = {}
    for name in a[keys[0]]:
        left = [a[k][name] for k in keys]
        right = [b[k][name] for k in keys]
        result[name] = dict(stockP99=c.distribution(left)["p99"], candidateP99=c.distribution(right)["p99"],
                            differences=c.distribution([y-x for x, y in zip(left, right, strict=True)]))
    return dict(stockNonempty=len(a), candidateNonempty=len(b), commonNonempty=len(keys),
                transactions=sum(n for _, n in keys), ns=result)


def controls(path, tools=None):
    if tools:
        binary, cli = (p.resolve() for p in tools)
        require((c.digest(binary), c.digest(cli)) == (c.capacity.NODE_SHA256, c.capacity.CLI_SHA256),
                "wrong control tools")
        path.mkdir()
        with TemporaryDirectory() as tmp:
            seed = Path(tmp) / "keys"
            c.generate(cli, seed, magic=c.MAGIC)
            details = c.populate(seed, c.read(c.DATA / "weights.json"))
            for k in CONTROL:
                record = c.trial(binary, cli, seed, details, Path(tmp)/f"run-{k}", security=k)
                save_control(path, record, k)
    controls = {}
    for k in CONTROL:
        security, summary, rows = load(path / f"stock-{k}.cbor.zst")
        require(security == k and summary["binary"] == c.capacity.NODE_SHA256
                and summary["cli"] == c.capacity.CLI_SHA256 and summary["signedCommitments"] is False
                and summary["outputs"] == c.OUTPUTS and summary["epochLength"] == c.EPOCH
                and summary["slotMs"] == c.SLOT_MS and summary["networkMagic"] == c.MAGIC
                and summary["blocks"] == len(rows) == 1033 and summary["tip"] == rows[-1][1]
                and summary["transactions"] == sum(r[2] for r in rows) == 8919
                and summary["scripts"] == 2230 and summary["seriesSha256"] == sha256(cbor2.dumps(rows)).hexdigest(),
                "unmatched window control")
        c.intervals(rows, False)
        controls[k] = summary, rows
    left, right = [controls[k][0] for k in CONTROL]
    require(left["genesis"] != right["genesis"]
            and all(left[key] == right[key] for key in ("demandSha256", "fundsSha256", "traffic", "probes")),
            "unmatched stock fixtures")
    results = {}
    for k, other in zip(CONTROL, reversed(CONTROL), strict=True):
        rows = controls[k][1]
        result = profile(rows, k)
        offsets = crossings(rows, 2*window(other))
        result["comparisonOffset"] = 2*window(other)
        result["firstAfterComparison"] = [
            dict(slot=rows[i][0], utcFromLeader=timings(rows[i])["utcFromLeader"]) for i in offsets]
        results[str(k)] = result
    return results


def save_control(path, record, k):
    summary, rows = c.audit(record, "stock", security=k)
    blob = zstandard.ZstdCompressor().compress(cbor2.dumps([k, summary, rows]))
    (path / f"stock-{k}.cbor.zst").write_bytes(blob)


def analyze():
    archive()
    with redirect_stdout(StringIO()):
        summary = c.retained(c.RETAINED)
    series = load(c.RETAINED / "clocks.cbor.zst")
    comparison = {}
    for label, suffix in (("original", ""), ("diagnostic", "-clocked")):
        a, b = "stock"+suffix, "candidate"+suffix
        left, right = [summary["results"][arm]["ns"] for arm in (a,b)]
        peaks = {}
        for field in ("peakKiB", "relayPeakKiB"):
            original, modified = (summary["runs"][arm][field] for arm in (a, b))
            peaks[field] = dict(stock=original, candidate=modified,
                                changePercent=round(100*(modified-original)/original, 3))
        comparison[label] = dict(deltaP99Ns={k:right[k]["p99"] - v["p99"] for k,v in left.items()},
                                 processMaxima=peaks, matching=matched(series[a],series[b]))
    return dict(comparison=comparison, arms={a:profile(rs, c.capacity.K) for a,rs in series.items()},
                stockControls=controls(c.RETAINED))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--zips", type=Path)
    modes.add_argument("--save-zips", type=Path)
    modes.add_argument("--run-controls", type=Path, nargs=3, metavar=("OUTPUT", "STOCK", "CLI"))
    modes.add_argument("--controls", type=Path)
    args = parser.parse_args()
    if args.run_controls:
        path, *tools = args.run_controls
        data = controls(path, tools)
    elif args.controls:
        data = controls(args.controls)
    else:
        if args.zips or args.save_zips:
            archive(args.zips, args.save_zips)
        data = analyze()
    print(json.dumps(data, indent=2))
