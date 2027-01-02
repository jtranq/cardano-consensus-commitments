"""Exercise a private producer and restarting relay under a contiguous mainnet demand trace."""

import argparse
from base64 import b64encode
import gzip
from hashlib import sha256
from itertools import accumulate
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import cbor2
import zstandard

import sustained
from election_trial import MAGIC
from v2_capacity import CLI_SHA256, K, NODE_SHA256, SLOT_MS, audit_chain
from v2_pair import (HEAP, LEAD, MAINNET_OUTPUTS, check_peer, identity, load_trial, read,
                     require, trial, write)

FULL = dict(outputs=MAINNET_OUTPUTS, slot_ms=SLOT_MS, lead=LEAD)
PILOT = dict(outputs=150_000, slot_ms=3, lead=24)
COMBINED = sustained.HISTORY.with_name("combined.json")


def candidate(suite):
    tools = read(suite)["tools"]
    require(tools == read(COMBINED)["manifest"]["tools"], "different combined release tools")
    return tools["build"]["candidate"]


def report(folder, suite, profile, *, create=False):
    signed = suite is not None
    require(profile == FULL or not signed, "pilot requires stock")
    data, archive = load_trial(folder, signed, suite, None, outputs=profile["outputs"])
    audit = sustained.Audit()
    result = audit_chain(data, signed=signed, heap=HEAP, demand=audit, **profile)
    peer = check_peer(data, result["perEpoch"], stop=sustained.STOP)
    outage = peer["outage"]
    result.update(peer, archive=archive, plan=data.get("plan"))
    result["offlineDemand"] = sustained.describe(
        audit.observed[outage["stopped"]+1:outage["offline"]+1])
    require(outage["opened"] < len(audit.observed)-1, "no observed traffic after restart")
    result["postRestartDemand"] = sustained.describe(audit.observed[outage["opened"]+1:])
    trace_file(folder, result, audit, create)
    verify(result, candidate(suite) if signed else None, profile)
    return result


def trace_file(folder, result, audit, create):
    trace = folder / "adopted.bin.zst"
    raw = b"".join(sustained.OBS.pack(*row) for row in audit.observed)
    result["adoptedSha256"] = sha256(raw).hexdigest()
    if create:
        trace.write_bytes(zstandard.ZstdCompressor().compress(raw))
    require(zstandard.ZstdDecompressor().decompress(trace.read_bytes()) == raw, "different block series")
    verify_trace(result, raw, burst=audit.burst)


def verify_adoptions(result, raw, *, burst=False, extended=False):
    """Replay demand and script counts from the compact series without the network archive."""
    require(sha256(raw).hexdigest() == result["adoptedSha256"], "changed adoption trace")
    observed = list(sustained.OBS.iter_unpack(raw))
    rows = sustained.selection(burst, extended=extended)[0]
    plan = sustained.layout(rows)
    targets = [i for i, row in enumerate(rows) for _ in range(row[3])]
    pos = slot = 0
    lags = []
    epochs = []
    for height, (current, gap, width, n, body, steps) in enumerate(observed):
        require((current > slot or height == 0) and current == slot+gap
                and 4 <= body <= 90112 and body < width and pos+n <= len(plan), "invalid block series")
        slot = current
        epoch = slot // result["epochLength"]
        if epoch == len(epochs):
            epochs.append(dict(blocks=0, transactions=0, scripts=0, deposits=0))
        require(epoch == len(epochs)-1, "missed epoch")
        group = plan[pos:pos+n]
        num = sum(t.script is not None for t in group)
        require(steps == num * sustained.BUDGET[1], "different script demand")
        epochs[-1]["blocks"] += 1
        epochs[-1]["transactions"] += n
        epochs[-1]["scripts"] += num
        epochs[-1]["deposits"] += sum(t.deposit for t in group)
        lags.extend(height-i for i in targets[pos:pos+n])
        pos += n
    data = result["workload"]
    require(epochs == result["perEpoch"] and slot == result["lastSlot"] and pos == len(plan)
            and min(lags) > 0 and data["blockLag"] == sustained.distribution(lags)
            and data["blockBodyBytes"] == sustained.totals(observed)[2]
            and data["backlog"] == sustained.backlog(rows, observed)
            and data["adopted"] == sustained.describe(observed), "inconsistent adoption metrics")
    return observed


def verify_trace(result, raw, *, burst=False):
    observed = verify_adoptions(result, raw, burst=burst)
    if burst:
        return observed
    outage = result["outage"]
    require(outage["opened"] < len(observed)-1, "no observed traffic after restart")
    require(result["offlineDemand"] == sustained.describe(observed[outage["stopped"]+1:outage["offline"]+1])
            and result["postRestartDemand"] == sustained.describe(observed[outage["opened"]+1:]),
            "different outage traffic")


def verify_demand(result, profile, *, burst=False, extended=False):
    """Check the receipt without trusting the run's own choice of profile or reference."""
    demand = result["workload"]
    require(demand["mainnet"] == sustained.reference(burst, extended=extended), "wrong mainnet window")
    rows = sustained.selection(burst, extended=extended)[0]
    observed = demand["adopted"]
    plan = sustained.layout(rows)
    counts = {sustained.digest(s).hex(): sum(t.script == s for t in plan)
              for s in (sustained.SUM, sustained.HASH)}
    require(demand["scriptCounts"] == counts and result["scripts"] == sum(counts.values())
            and observed["steps"]["total"] == result["scripts"] * sustained.BUDGET[1]
            and observed["steps"]["maximum"] <= 20_000_000_000, "wrong execution demand")
    backlog = demand["backlog"]
    require(0 <= backlog["afterEightMore"] <= backlog["afterDemand"] <= backlog["peak"] <= len(plan)
            and bool(backlog["afterEightMore"]) == bool(backlog["extraBlocks"])
            and 0 <= backlog["extraBlocks"] < len(rows), "wrong backlog")
    require(result["demandRows"] == len(rows)
            and result["transactions"] == demand["freshInputs"] == len(plan) == observed["transactions"]["total"]
            and result["blocks"] == observed["blocks"] == len(rows) + 9 + backlog["extraBlocks"]
            and result["rejection"] == "PlutusV2 evaluation failed", "missing demand")
    require((result["outputs"], result["slotMs"], result["leadSeconds"])
            == (profile["outputs"], profile["slot_ms"], profile["lead"])
            and result["heapLimitMiB"] == HEAP and result["cli"] == CLI_SHA256, "wrong profile")
    epochs = result["perEpoch"]
    require(len(epochs) >= (3 if burst else 4) and len(result["roots"]) == len(epochs) + 1
            and all(e["scripts"] > 0 for e in epochs[:-1])
            and all(sum(e[k] for e in epochs) == result[k] for k in ("transactions", "blocks", "scripts"))
            and sum(e["deposits"] for e in epochs) == sum(r[3] > 0 for r in rows), "wrong epochs")
    require(result["pools"] == 2875 and result["epochLength"] == 20 * K
            and result["networkMagic"] == MAGIC and len(result["probes"]) == 3
            and result["firstStakeChange"] == epochs[0]["deposits"] * sustained.PAYMENT > 0
            and result["traffic"] == sha256(sustained.HISTORY.read_bytes()).hexdigest()
            and result["roots"][0] == result["roots"][1] != result["roots"][2],
            "wrong workload configuration or promotion")
    if not burst:
        require(result["linkBytes"] > 0 and len(result["relayPeakKiB"]) == 2
                and all(type(n) is int and n > 0 for n in [result["peakKiB"], *result["relayPeakKiB"]]),
                "incomplete process record")
    return epochs


def verify(result, build, profile, *, extended=False):
    epochs = verify_demand(result, profile, extended=extended)
    outage = result["outage"]
    require(0 < outage["before"] <= outage["stopped"] and outage["stopped"] >= sustained.STOP
            and outage["stopped"] + sustained.MIN_OFFLINE <= outage["offline"]
            <= outage["opened"] < result["blocks"] <= outage["after"] + 1
            and any(outage["stopped"] < n <= outage["offline"]
                    for n in accumulate(e["blocks"] for e in epochs)), "missed relay restart")
    for section, count in (("offlineDemand", outage["offline"] - outage["stopped"]),
                           ("postRestartDemand", result["blocks"] - outage["opened"] - 1)):
        part = result[section]
        require(part["blocks"] == count
                and 0 < part["steps"]["total"] <= result["workload"]["adopted"]["steps"]["total"]
                and 0 < part["transactions"]["total"] <= result["transactions"], "missing traffic around outage")
    if build:
        require(result["signedCommitments"] is True and result["tool"] == "candidate"
                and {k: result[k] for k in ("binary", "plan")} == build
                and len(result["boundaryProofs"]) == len(epochs), "wrong candidate")
        for i, proof in enumerate(result["boundaryProofs"]):
            require(proof["roots"] == result["roots"][i:i+2]
                    and proof["valid"] == 2*result["pools"] and proof["rejected"] == 7*proof["valid"],
                    "incomplete boundary proofs")
    else:
        require(result["signedCommitments"] is False and result["tool"] == "stock"
                and result["binary"] == NODE_SHA256 and result["plan"] is None, "wrong control")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--run", type=Path, nargs=2, metavar=("NODE", "CLI"))
    parser.add_argument("--pilot", action="store_true", help="use 150,000 outputs and faster slots")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--stock", action="store_true")
    mode.add_argument("--suite", type=Path)
    args = parser.parse_args()
    if args.pilot and not args.stock:
        parser.error("--pilot requires --stock")
    profile = PILOT if args.pilot else FULL
    if args.run:
        node, cli = (p.resolve() for p in args.run)
        if args.suite:
            require(identity(node, cli, True) == candidate(args.suite), "different node")
        args.output.mkdir(parents=True)
        with TemporaryDirectory() as tmp:
            try:
                data = trial(node, cli, Path(tmp), not args.stock, rows=sustained.window()[0], **profile)
            except Exception:
                for path in (Path(tmp) / "network").glob("*/stderr"):
                    print(path.parent.name, path.read_text()[-1800:], flush=True)
                raise
        with gzip.GzipFile(args.output / "network.cbor.gz", "wb", compresslevel=1, mtime=0) as stream:
            cbor2.dump(data, stream)
        del data
    summary = report(args.output, args.suite, profile, create=bool(args.run))
    receipt(args.output, summary, bool(args.run))


def receipt(folder, summary, create):
    path = folder / "summary.json"
    if create:
        write(path, summary)
    require(read(path) == summary, "changed summary")
    print(json.dumps(summary, indent=2))
    print("Sustained summary SHA-256", sha256(path.read_bytes()).hexdigest())
    if create:
        encoded = b64encode((folder / "adopted.bin.zst").read_bytes()).decode()
        for i in range(0, len(encoded), 2048):
            print("Adopted blocks", encoded[i:i+2048])


if __name__ == "__main__":
    main()
