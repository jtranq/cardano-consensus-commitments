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
import v2_sustained as run
from election_trial import MAGIC, require
from restore_artifact import restore
from v2_candidate import check as combined
from v2_suite import verify as verify_suite


ROOT = sustained.HISTORY.parent / "sustained"
NAMES = ("pilot", "stock", "candidate")
REPO = "jtranq/cardano-consensus-commitments"


def check_progress(samples, observed, epochs):
    """Bind logged epoch and cutoff counts to independently counted adopted blocks."""
    due = [0]
    for row in sustained.window()[0]:
        due.append(due[-1] + row[3])
    positions = {sustained.ROWS + 8}
    height = 0
    for epoch in epochs:
        positions.add(height)
        height += epoch["blocks"]
    require([s["height"] for s in samples] == sorted(positions), "missing progress samples")
    last = 0
    for point in samples:
        height = point["height"]
        included = sum(row[3] for row in observed[:height+1])
        # A submit response and the local log reader can race by one transaction.
        require(point["included"] == included <= point["sent"] + 1
                and last <= point["sent"] <= due[min(height, sustained.ROWS)],
                "inconsistent submission progress")
        last = point["sent"]


def verify_series(name, record, build, folder=ROOT):
    raw = (folder / (name + ".json")).read_bytes()
    require(sha256(raw).hexdigest() == record["summarySha256"], "different summary")
    summary = json.loads(raw)
    data = zstandard.ZstdDecompressor().decompress((folder / (name + ".bin.zst")).read_bytes())
    run.verify(summary, build, run.PILOT if name == "pilot" else run.FULL)
    run.verify_trace(summary, data)
    require(summary["pools"] == 2875 and summary["epochLength"] == 14000
            and summary["networkMagic"] == MAGIC and summary["linkBytes"] > 0
            and summary["firstStakeChange"] == summary["perEpoch"][0]["deposits"]*sustained.PAYMENT > 0
            and summary["traffic"] == sha256(sustained.HISTORY.read_bytes()).hexdigest()
            and summary["roots"][0] == summary["roots"][1] != summary["roots"][2],
            "wrong workload configuration or promotion")
    require(all(n > 0 for n in [summary["peakKiB"], *summary["relayPeakKiB"]])
            and len(summary["relayPeakKiB"]) == 2 and len(summary["probes"]) == 3,
            "incomplete process record")
    observed = list(sustained.OBS.iter_unpack(data))
    check_progress(record["samples"], observed, summary["perEpoch"])
    if name in ("stock", "sensitivity"):
        settings = snapshot_pressure.DEFAULT if name == "stock" else snapshot_pressure.EPOCH
        snapshot_pressure.check(run.read(folder / (name + "-snapshots.json")), summary, data, settings)
    return summary


def check(evidence, download=False):
    require(evidence["conclusion"] == "success" and re.fullmatch(
        f"https://github.com/{REPO}/actions/runs/[0-9]+/job/[0-9]+", evidence["job"])
        and re.fullmatch("[0-9a-f]{40}", evidence["commit"])
        and re.fullmatch("[0-9a-f]{64}", evidence["suiteSha256"]), "unexpected candidate job")
    archives = evidence["archives"]
    require([a["name"] for a in archives] == ["v2-public-evidence", "v2-sustained"]
            and len({a["id"] for a in archives}) == 2
            and all(re.fullmatch("sha256:[0-9a-f]{64}", a["digest"]) and a["size_in_bytes"] > 0
                    for a in archives), "wrong candidate archives")
    build = combined(run.read(run.COMBINED))
    results = {name: verify_series(name, evidence[name], build if name == "candidate" else None)
               for name in NAMES}
    require(len({r["genesis"] for r in results.values()}) == len(results), "repeated network")
    if download:
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for item in archives:
                restore(REPO, str(item["id"]), item["digest"], folder / item["name"])
            suite = folder / "v2-public-evidence"
            verify_suite(suite, evidence["suiteSha256"])
            trial = folder / "v2-sustained"
            require((trial / "summary.json").read_bytes() == (ROOT / "candidate.json").read_bytes()
                    and run.report(trial, suite / "suite.json", run.FULL) == results["candidate"],
                    "candidate archive disagreement")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--restore", action="store_true", help="download both pinned archives via gh")
    args = parser.parse_args()
    results = check(run.read(ROOT / "evidence.json"), args.restore)
    for name, result in results.items():
        print(name, result["blocks"], "blocks through slot", result["lastSlot"],
              "backlog", result["workload"]["backlog"])
