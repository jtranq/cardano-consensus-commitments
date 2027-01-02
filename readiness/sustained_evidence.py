"""Check stock and candidate adoption series and optionally reprocess the original private network."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import zstandard

import sustained
import snapshot_pressure
import v2_burst
import v2_sustained as run
from election_trial import require
from restore_artifact import retrieve
from v2_candidate import check as combined, unpack
from v2_suite import verify as verify_suite


ROOT = sustained.HISTORY.parent / "sustained"
NAMES = ("pilot", "stock", "candidate")
REPO = "jtranq/cardano-consensus-commitments"


def check_progress(samples, observed, epochs, *, burst=False, extended=False):
    """Bind logged epoch and cutoff counts to independently counted adopted blocks."""
    due = [0]
    rows = sustained.selection(burst, extended=extended)[0]
    for row in rows:
        due.append(due[-1] + row[3])
    # The driver emits both samples if a new epoch starts exactly at the cutoff.
    positions = [len(rows) + 8]
    height = 0
    for epoch in epochs:
        positions.append(height)
        height += epoch["blocks"]
    require([s["height"] for s in samples] == sorted(positions), "missing progress samples")
    last = 0
    for point in samples:
        height = point["height"]
        included = sum(row[3] for row in observed[:height+1])
        # A submit response and the local log reader can race by one transaction.
        require(point["included"] == included <= point["sent"] + 1
                and last <= point["sent"] <= due[min(height, len(rows))],
                "inconsistent submission progress")
        last = point["sent"]


def verify_series(name, record, build, folder=ROOT):
    raw = (folder / (name + ".json")).read_bytes()
    require(sha256(raw).hexdigest() == record["summarySha256"], "different summary")
    summary = json.loads(raw)
    data = zstandard.ZstdDecompressor().decompress((folder / (name + ".bin.zst")).read_bytes())
    run.verify(summary, build, run.PILOT if name == "pilot" else run.FULL)
    run.verify_trace(summary, data)
    observed = list(sustained.OBS.iter_unpack(data))
    check_progress(record["samples"], observed, summary["perEpoch"])
    if name == "stock":
        snapshot_pressure.check(run.read(folder / "stock-snapshots.json"), summary, data,
                                snapshot_pressure.DEFAULT)
    return summary


def verify_burst(name, record, build):
    folder = ROOT.with_name("burst")
    raw = (folder / (name + ".json")).read_bytes()
    require(sha256(raw).hexdigest() == record["summarySha256"], "different burst summary")
    summary = json.loads(raw)
    data = zstandard.ZstdDecompressor().decompress((folder / (name + ".bin.zst")).read_bytes())
    observed = run.verify_trace(summary, data, burst=True)
    check_progress(record["samples"], observed, summary["perEpoch"], burst=True)
    profile = {"pilot": v2_burst.PILOT, "partition": v2_burst.PARTITION}.get(name, run.FULL)
    v2_burst.verify(summary, observed, "partition" if name == "pilot" else name, profile, build)
    return summary


def verify_extended(name, record, build):
    raw = (ROOT / (name + ".json")).read_bytes()
    sample = (ROOT / (name + "-snapshots.json")).read_bytes()
    require(sha256(raw).hexdigest() == record["summarySha256"]
            and sha256(sample).hexdigest() == record["snapshotsSha256"], "different extended receipt")
    summary = json.loads(raw)
    data = zstandard.ZstdDecompressor().decompress((ROOT / (name + ".bin.zst")).read_bytes())
    snapshot_pressure.verify(summary, data, json.loads(sample), extended=True, build=build)
    check_progress(record["samples"], list(sustained.OBS.iter_unpack(data)), summary["perEpoch"],
                   extended=True)
    return summary


def check(evidence, download=False, *, burst=False, extended=False, zips=None, save_zips=None):
    require(int(download) + (zips is not None) + (save_zips is not None) <= 1,
            "choose one archive source")
    require(not (burst and extended), "mixed workload")
    require(evidence["conclusion"] == "success" and re.fullmatch(
        f"https://github.com/{REPO}/actions/runs/[0-9]+/job/[0-9]+", evidence["job"])
        and re.fullmatch("[0-9a-f]{40}", evidence["commit"])
        and re.fullmatch("[0-9a-f]{64}", evidence["suiteSha256"]), "unexpected candidate job")
    archives = evidence["archives"]
    label = "v2-burst-faults" if burst else ("v2-extended" if extended else "v2-sustained")
    require([a["name"] for a in archives] == ["v2-public-evidence", label]
            and len({a["id"] for a in archives}) == 2
            and all(re.fullmatch("sha256:[0-9a-f]{64}", a["digest"]) and a["size_in_bytes"] > 0
                    for a in archives), "wrong candidate archives")
    build = combined(run.read(run.COMBINED))
    if burst:
        results = {name: verify_burst(name, evidence[name], None if name == "pilot" else build)
                   for name in ("pilot", *v2_burst.MODES)}
        require(results["missing"]["controlBinary"] != results["incorrect"]["controlBinary"],
                "same negative producer")
    elif extended:
        results = {name: verify_extended(name, evidence[name], build if name == "signed-extended" else None)
                   for name in ("extended", "signed-extended")}
    else:
        results = {name: verify_series(name, evidence[name], build if name == "candidate" else None)
                   for name in NAMES}
    require(len({r["genesis"] for r in results.values()}) == len(results), "repeated network")
    if download or zips is not None or save_zips is not None:
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            if zips is None:
                zips = save_zips if save_zips is not None else folder / "downloads"
                zips.mkdir()
                for item in archives:
                    retrieve(REPO, str(item["id"]), item["digest"], zips / (item["name"] + ".zip"))
            unpack(archives, zips, folder)
            suite = folder / "v2-public-evidence"
            verify_suite(suite, evidence["suiteSha256"])
            primary = "signed-extended" if extended else "candidate"
            for mode in (v2_burst.MODES if burst else (primary,)):
                trial = folder / label / mode if burst else folder / label
                reference = ROOT.with_name("burst") if burst else ROOT
                if burst:
                    actual = v2_burst.report(trial, suite / "suite.json", mode)
                elif extended:
                    actual = snapshot_pressure.diagnostic(trial, suite=suite / "suite.json", extended=True)
                else:
                    actual = run.report(trial, suite / "suite.json", run.FULL)
                require((trial / "summary.json").read_bytes() == (reference / (mode+".json")).read_bytes()
                        and actual == results[mode], "candidate archive disagreement")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--restore", action="store_true", help="download both pinned archives via gh")
    source.add_argument("--save-zips", type=Path, help="download, preserve in a new directory and recheck")
    source.add_argument("--zips", type=Path, help="recheck from the two original ZIPs offline")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--burst", action="store_true", help="verify signed faults and the competing branch")
    mode.add_argument("--extended", action="store_true", help="verify the longer snapshot exercise")
    args = parser.parse_args()
    root = ROOT.with_name("burst") if args.burst else ROOT
    path = root / ("evidence-extended.json" if args.extended else "evidence.json")
    results = check(run.read(path), args.restore, burst=args.burst, extended=args.extended,
                    zips=args.zips, save_zips=args.save_zips)
    for name, result in results.items():
        print(name, result["blocks"], "blocks through slot", result["lastSlot"],
              "backlog", result["workload"]["backlog"])
