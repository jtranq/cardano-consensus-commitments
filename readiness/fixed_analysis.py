"""Describe paired cold replays without pooling blocks across processes or workloads."""

import argparse
from contextlib import redirect_stdout
import json
from pathlib import Path
import re
from statistics import median
import sys
from tempfile import TemporaryDirectory

from clock_analysis import load
import fixed_replay as replay
from election_trial import require
from restore_artifact import restore


def difference(left, right, instrumented):
    a, b = replay.METERS if instrumented else (replay.ORIGINAL, replay.VARIANT)
    sides = {r["exe"]:r for r in (left,right)}
    require(set(sides) == {a,b} and left["index"]+1 == right["index"]
            and all(r["first"] == 0 and r["count"] == 1033 and r["fromSnapshot"] is None
                    for r in sides.values()), "not a cold replay pair")
    base, patch = sides[a], sides[b]
    row = dict(indices=[left["index"],right["index"]], first=left["exe"])
    for k in ("selectionNs","pushToValidNs","peakKiB","allocated","copied","maximumResidency"):
        row[k] = patch[k] - base[k]
        row[k+"Percent"] = 100*row[k]/base[k]
    if instrumented:
        row["sumNs"] = patch["sumNs"] - base["sumNs"]
        for k in ("p50","p99","maximum"):
            row[k+"Ns"] = patch["validationNs"][k] - base["validationNs"][k]
        for k in ("boundaries","firstAfterForce"):
            values = []
            for p,q in zip(base[k],patch[k],strict=True):
                require(all(p[key] == q[key] for key in ("height","slot","transactions")),
                        "misaligned diagnostic event")
                values.append(q["durationNs"] - p["durationNs"])
            row[k] = values
    return row


def comparisons(observations):
    rows = [r for r in observations if r["fromSnapshot"] is None]
    require([r["index"] for r in rows] == list(range(8)), "incomplete replay schedule")
    pairs = [difference(rows[i], rows[i+1], i in (2,4)) for i in (0,2,4,6)]
    require({pair["first"] for pair in pairs} == set(replay.ORDER), "unbalanced order")
    return dict(original=[pairs[0],pairs[3]], diagnostic=pairs[1:3])


def analyze(folder):
    report = replay.check(folder)
    data = load(folder/replay.FILES[0])
    result = dict(host=report["host"], networks={}, closedEvents=0, processes=0)
    for network in report["networks"]:
        rows = network["observations"]
        result["networks"][network["name"]] = comparisons(rows)
        result["closedEvents"] += sum(r["closedEvent"] for r in rows)
        result["processes"] += len(rows)
    full = data["networks"][-1]
    outgoing = [r["outgoing"] for r in full["rows"] if r["outgoing"]]
    a,b = outgoing
    result.update(snapshotSlots=[a["slot"],b["slot"]], identicalSnapshots=(a==b))
    return result


def verify_archive():
    receipt = replay.read(replay.OUT/"evidence.json")
    arc = receipt["archive"]
    require(arc["name"] == "v2-fixed-replay" and re.fullmatch("[0-9a-f]{40}",receipt["commit"])
            and re.fullmatch(f"https://github.com/{replay.inputs.REPO}/actions/runs/[0-9]+/job/[0-9]+",
                             receipt["job"]), "different repository or archive")
    with TemporaryDirectory() as tmp:
        path = Path(tmp)/"verified"
        restore(replay.inputs.REPO, str(arc["id"]), arc["digest"], path)
        require({p.name:replay.digest(p) for p in path.iterdir()} == receipt["files"],
                "different archived observations")


def table(data):
    print("| Chain | First clean | Selection, % | Peak RSS, % | Allocated, MiB | First timed | Sum, ms | p99, ms | Epoch, ms | Reward, ms |")
    print("| --- | --- | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |")
    for name, rows in data["networks"].items():
        for clean, timed in zip(rows["original"], rows["diagnostic"], strict=True):
            # Show the same half of each schedule together. The two columns
            # have opposite first arms and measure different processes.
            print(f'| {name} | {clean["first"]} | {clean["selectionNsPercent"]:+.2f} | '
                  f'{clean["peakKiBPercent"]:+.2f} | {clean["allocated"]/2**20:+.2f} | {timed["first"]} | '
                  f'{timed["sumNs"]/1e6:+.2f} | {timed["p99Ns"]/1e6:+.3f} | '
                  f'{median(timed["boundaries"])/1e6:+.3f} | {median(timed["firstAfterForce"])/1e6:+.3f} |')


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=replay.OUT)
    parser.add_argument("--archive", action="store_true", help="verify the original Actions ZIP with GitHub CLI")
    parser.add_argument("--table", action="store_true")
    args = parser.parse_args()
    with redirect_stdout(sys.stderr):
        if args.archive:
            if args.folder.resolve() != replay.OUT.resolve():
                parser.error("--archive checks only the retained records")
            verify_archive()
        results = analyze(args.folder)
    if args.table:
        table(results)
    else:
        print(json.dumps(results, indent=2))
