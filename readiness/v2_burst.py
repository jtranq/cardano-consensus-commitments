"""Exercise signed late failures and a competing branch in the high-demand interval."""

import argparse
import gzip
from pathlib import Path
from tempfile import TemporaryDirectory

import cbor2

import sustained
from election_trial import MAGIC, require
from v2_capacity import audit_chain
import v2_pair as pair
import v2_partition as fork
import v2_sustained as run

PILOT = dict(outputs=150_000, slot_ms=5, lead=24)
PARTITION = dict(run.FULL, slot_ms=fork.SLOT_MS)
MODES = ("missing", "incorrect", "partition")


def verify(result, observed, mode, profile, build):
    epochs = run.verify_demand(result, profile, burst=True)
    require(result["pools"] == 2875 and result["epochLength"] == fork.EPOCH
            and result["networkMagic"] == MAGIC
            and result["firstStakeChange"] == sustained.PAYMENT * epochs[0]["deposits"] > 0,
            "wrong promoted stake or network")
    if build is None:
        require(mode == "partition" and profile == PILOT and result["binary"] == pair.NODE_SHA256
                and result["plan"] is None and result["signedCommitments"] is False
                and result["tool"] == "stock", "wrong partition control")
    else:
        require({k: result[k] for k in ("binary", "plan")} == build, "different candidate")
        proofs = result["boundaryProofs" if mode == "partition" else "expectedBoundaryProofs"]
        require(len(proofs) == len(epochs) and all(
            row["valid"] == 5750 and row["rejected"] == 40250 and row["roots"] == result["roots"][i:i+2]
            for i, row in enumerate(proofs)), "incomplete burst proofs")
    if mode == "partition":
        opened = result["opened"]["block"]
        require((build is None or (result["signedCommitments"] is True and result["tool"] == "candidate"))
                and result["securityParam"] == fork.K and result["discardedScripts"] > 0
                and 0 < result["rollbackBlocks"] == result["discardedBlocks"]-result["commonBlocks"] <= fork.K
                and result["discard"]["block"] + 1 == result["discardedBlocks"]
                and result["discard"]["slot"] // fork.EPOCH == 2
                and result["discardedRoots"][2] != result["roots"][2]
                and result["discardedBlocks"] <= result["beforeRejoin"]["block"] <= opened
                and result["peerEnd"]["block"] >= result["blocks"]-1
                and observed[opened][0] == result["opened"]["slot"]
                and result["postRestartDemand"] == sustained.describe(observed[opened+1:])
                and result["postRestartDemand"]["steps"]["total"] > 0, "wrong branch recovery")
        return
    bad, tip = result["firstInvalid"], result["relayTip"]
    height = next(i for i,r in enumerate(observed) if r[0] // fork.EPOCH == 2 and r[3])
    require(result["tool"] == "control" and result["signedCommitments"] is False
            and result["control"] == mode and mode in ("incorrect", "missing")
            and result["controlBinary"] not in (result["binary"], pair.NODE_SHA256)
            and result["rejectionReason"] == "InvalidCommitment"
            and result["validatedBlocks"] == height == bad["height"] == tip["block"]+1
            and bad["slot"] == observed[height][0] and bad["transactions"] == observed[height][3]
            and tip["slot"] == observed[height-1][0] and tip["hash"] == bad["parent"]
            and (bad["supplied"] is None) == (mode == "missing") and bad["expected"] != bad["supplied"]
            and result["invalidBlocks"] == sum(1 for r in observed if r[0]//fork.EPOCH == 2 and r[3])
            and result["validatedTransactions"] == sum(row[3] for row in observed[:height]) > 0
            and result["validatedScripts"] * sustained.BUDGET[1] == sum(row[5] for row in observed[:height]) > 0,
            "wrong accepted prefix or fault")


def report(folder, suite, mode, *, create=False):
    signed = suite is not None
    fault = mode if mode != "partition" else None
    require(mode in MODES and (signed or not fault), "invalid burst profile")
    profile = (run.FULL if fault else PARTITION) if signed else PILOT
    data, archive = pair.load_trial(folder, signed, suite, fault, outputs=profile["outputs"])
    audit = sustained.Audit(burst=True)
    if fault:
        result = audit_chain(data, signed=True, fault=fault, heap=pair.HEAP, demand=audit, **profile)
        result.update(pair.check_control(data, result), plan=data["plan"])
    else:
        result = fork.audit(data, signed, demand=audit, **profile)
        result["postRestartDemand"] = sustained.describe(audit.observed[result["opened"]["block"]+1:])
    result["archive"] = archive
    run.trace_file(folder, result, audit, create)
    verify(result, audit.observed, mode, profile, run.candidate(suite) if signed else None)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("case", choices=MODES)
    parser.add_argument("--run", type=Path, nargs=2, metavar=("NODE", "CLI"))
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--pilot", action="store_true", help="reduced stock partition")
    group.add_argument("--suite", type=Path)
    args = parser.parse_args()
    if args.pilot and args.case != "partition":
        parser.error("signed faults require the combined candidate suite")
    if args.run:
        node, cli = (p.resolve() for p in args.run)
        signed = args.suite is not None
        if signed:
            require(pair.identity(node, cli, True) == run.candidate(args.suite), "different node")
        args.output.mkdir(parents=True)
        with TemporaryDirectory() as tmp:
            try:
                if args.case == "partition":
                    data = fork.trial(node, cli, Path(tmp), signed, burst=True,
                                      **(PARTITION if signed else PILOT))
                else:
                    data = pair.trial(node, cli, Path(tmp), True, args.case,
                                      rows=sustained.selection(True)[0])
            except Exception:
                for path in (Path(tmp)/"network").glob("*/stderr"):
                    print(path.parent.name, path.read_text()[-1800:], flush=True)
                raise
        with gzip.GzipFile(args.output / "network.cbor.gz", "wb", compresslevel=1, mtime=0) as stream:
            cbor2.dump(data, stream)
        del data
    summary = report(args.output, args.suite, args.case, create=bool(args.run))
    run.receipt(args.output, summary, bool(args.run))


if __name__ == "__main__":
    main()
