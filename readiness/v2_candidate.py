"""Cross-check a combined private run, optionally reprocessing all downloaded artifacts."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import activation_vectors
from election_trial import MAGIC, require
from v2_activation import report as activation_report
from v2_capacity import CLI_SHA256, NODE_SHA256
from v2_pair import load_trial, report as pair_report
from v2_partition import audit as branch_report
from v2_replay import PIN, ROOT, digest, input_record
from v2_suite import verify as verify_suite

NAMES = ("v2-public-evidence", "v2-activation", "v2-full-size-pair",
         "v2-delayed-controls", "v2-partition")


def encoded(record):
    return (json.dumps(record, indent=2) + "\n").encode()


def check_private(record):
    manifest = record["manifest"]
    tools = manifest["tools"]
    build = tools["build"]
    candidate = build["candidate"]
    inputs = input_record({"honest": candidate["binary"], "honest.plan.json": candidate["plan"],
                           "v2-analyser": build["analyser"], "v2-analyser.plan.json": build["analyserPlan"]})
    require(inputs == tools["inputs"] and manifest["source"] == PIN
            and digest(ROOT / "devnet/v2/Commitment.hs") == PIN
            and digest(ROOT / "readiness/v2-replay.patch") == manifest["observer"],
            "wrong node or observer sources")
    require(sha256(encoded(manifest)).hexdigest() == record["pin"], "different suite")
    for key in ("fork", "relays"):
        require(sha256(encoded(record[key])).hexdigest() == manifest[key], "changed private trial")
    require(record["fork"]["build"] == build and record["relays"]["candidate"] == candidate
            and record["fork"]["cli"] == record["relays"]["cli"] == tools["cli"] == CLI_SHA256,
            "private trials used different tools")
    activation = record["activation"]
    ids = activation["tools"]
    require(activation["signed"] is True and ids["stock"] == tools["stock"] == NODE_SHA256
            and ids["cli"] == CLI_SHA256 and ids["incorrect"] == tools["incompatible"]
            and len({ids[k] for k in ("binary", "stock", "incorrect", "early")}) == 4
            and {k: ids[k] for k in candidate} == candidate, "activation candidate mismatch")
    activation_vectors.check(activation, record["vectors"])
    view = activation["positive"]
    require(0 < view["legacyBlocks"] <= view["epochs"][0]["blocks"]
            and view["epochs"][0]["slot"] <= view["restoredSlot"] < view["epochs"][1]["slot"],
            "wrong legacy prefix or snapshot")
    return candidate


def check_load(record, candidate):
    pair, fork = record["fullSize"], record["partition"]
    missing, incorrect = record["controls"]
    require(len({candidate["binary"], missing["controlBinary"], incorrect["controlBinary"]}) == 3,
            "wrong control binaries")
    for trial in (pair, missing, incorrect, fork):
        require({k: trial[k] for k in candidate} == candidate and trial["cli"] == CLI_SHA256
                and trial["networkMagic"] == MAGIC and trial["signedCommitments"] is ("control" not in trial),
                "load candidate mismatch")
        require(trial["outputs"] == 10734520 and trial["pools"] == 2875 and trial["demandRows"] == 1024
                and trial["transactions"] == 8919 and trial["scripts"] == 2230 and trial["blocks"] >= 1033
                and trial["traffic"] == pair["traffic"] and trial["scriptBlake2b256"] == pair["scriptBlake2b256"],
                "workload mismatch")
        for field in ("blocks", "transactions", "scripts"):
            require(sum(epoch[field] for epoch in trial["perEpoch"]) == trial[field], "wrong totals")
        require(all(e["scripts"] > 0 for e in trial["perEpoch"][:3])
                and trial["rejection"] == "PlutusV2 evaluation failed", "script exercise mismatch")
        proofs = trial["expectedBoundaryProofs" if "control" in trial else "boundaryProofs"]
        require(len(proofs) == len(trial["perEpoch"]) >= 3 and all(p["valid"] == 5750 and p["rejected"] == 40250
                                         for p in proofs), "incomplete pool comparisons")
    off = pair["outage"]
    require(0 < off["before"] <= off["stopped"] < pair["perEpoch"][0]["blocks"] <= off["offline"]
            <= off["opened"] and off["offline"] < pair["blocks"] <= off["after"] + 1, "missed restart")
    for name, trial in (("missing", missing), ("incorrect", incorrect)):
        first = trial["firstInvalid"]
        require(trial["control"] == name and trial["rejectionReason"] == "InvalidCommitment"
                and first["height"] == trial["validatedBlocks"] == trial["relayTip"]["block"] + 1
                and first["slot"] // trial["epochLength"] == 2 and first["transactions"] > 0
                and first["parent"] == trial["relayTip"]["hash"] and first["expected"] != first["supplied"]
                and (first["supplied"] is None) == (name == "missing"), "wrong rejection")
    require(fork["commonBlocks"] + fork["rollbackBlocks"] == fork["discardedBlocks"]
            == fork["discard"]["block"] + 1 and 0 < fork["rollbackBlocks"] <= fork["securityParam"]
            and fork["discard"]["slot"] // fork["epochLength"] == 2
            and fork["discard"]["block"] < fork["switched"]["block"]
            and fork["opened"]["block"] < fork["blocks"] <= fork["peerEnd"]["block"] + 1
            and fork["roots"][2] != fork["discardedRoots"][2], "wrong rollback")


def reprocess(record, artifacts):
    suite, activation, pair, controls, fork = (artifacts / name for name in NAMES)
    require(verify_suite(suite, record["pin"]) == record["manifest"], "private suite mismatch")
    path = suite / "suite.json"

    def compare(folder, actual, expected):
        require(actual == expected and (folder / "summary.json").read_bytes() == encoded(expected),
                f"changed evidence in {folder.name}")

    compare(activation, activation_report(activation, path), record["activation"])
    compare(pair, pair_report(pair, True, path), record["fullSize"])
    for trial in record["controls"]:
        fault = trial["control"]
        folder = controls / fault
        compare(folder, pair_report(folder, True, path, fault), trial)
    data, archive = load_trial(fork, True, path, None)
    compare(fork, branch_report(data, True) | dict(archive=archive), record["partition"])


def unpack(archives, downloads, dest):
    """Bind original zip bytes to the archived Actions digests before extracting."""
    paths = [p for p in downloads.rglob("*") if p.is_file()]
    by_hash = {"sha256:" + digest(path): path for path in paths}
    require(len(paths) == len(by_hash) == len(archives)
            and set(by_hash) == {a["digest"] for a in archives}, "missing or changed archive")
    for item in archives:
        path = by_hash[item["digest"]]
        require(path.stat().st_size == item["size_in_bytes"], "wrong archive size")
        with ZipFile(path) as source:
            members = source.namelist()
            require(len(members) == len(set(members))
                    and all(not Path(n).is_absolute() and ".." not in Path(n).parts
                            for n in members), "invalid archive members")
            source.extractall(dest / item["name"])
        print("Verified", item["name"], item["digest"], flush=True)


def check(record, artifacts=None, downloads=None):
    require([a["name"] for a in record["archives"]] == list(NAMES), "incomplete combined job")
    require((record["conclusion"], record["failedSteps"]) in
            (("success", []), ("failure", ["Download the rejection records"])),
            "unexpected candidate failure")
    candidate = check_private(record)
    check_load(record, candidate)
    if artifacts:
        reprocess(record, artifacts)
    if downloads:
        with TemporaryDirectory() as tmp:
            unpack(record["archives"], downloads, Path(tmp))
            reprocess(record, Path(tmp))
    return candidate


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--artifacts", type=Path, help="directory containing all five extracted archives")
    mode.add_argument("--zips", type=Path, help="directory containing all five original zip files")
    args = parser.parse_args()
    record = json.loads(args.record.read_bytes())
    print("Original job", record["conclusion"], record["failedSteps"], flush=True)
    identity = check(record, args.artifacts, args.zips)
    print("Checked combined private record and ten signed examples", identity)
    print("Full archives reprocessed", bool(args.artifacts or args.zips))
