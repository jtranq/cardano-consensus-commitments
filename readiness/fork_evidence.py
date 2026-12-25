"""Export only block data and timing markers from the local diagnostic."""

from datetime import datetime
import gzip
import json
from pathlib import Path

from fork_trial import SITES, ORDER
from phases import events as runtime_events, intervals
from testnet import PUSH
from wan import audit, events, read, distribution, at_us

SWITCH = "TraceAddBlockEvent.SwitchedToAFork"


def save(path, value):
    data = json.dumps(value, separators=(",", ":")).encode()
    path.write_bytes(gzip.compress(data, mtime=0))


def trace(folder, forged, start):
    marks = []
    for event in events(folder / "events.jsonl"):
        d = event["data"]
        kind = d.get("kind")
        if kind == "TraceForgedBlock":
            parent = d["blockPrev"] if d["blockNo"] else None
            if d["block"] in forged:
                raise ValueError("duplicate forge")
            forged[d["block"]] = [parent, d["blockNo"], d["slot"]]
        if kind == "InvalidBlock":
            raise ValueError("invalid block")
        if kind == PUSH:
            point = d["currentBlock"]
            row = [
                "push",
                d["startingBlock"].split("@")[0],
                d["targetBlock"].split("@")[0],
            ]
        elif kind == "ValidCandidate":
            point = d["block"]
            row = ["valid"]
        elif kind == SWITCH:
            point = d["newtip"]
            row = ["switch"]
        else:
            continue
        us = at_us(datetime.fromisoformat(event["at"])) - start * 10**6
        marks.append([us, point.split("@")[0], *row])

    clock = []
    data = (folder / "node.eventlog").read_bytes()
    spans = list(intervals(runtime_events(data, wall_clock=clock)))
    (offset,) = clock
    offset -= start * 10**9
    gc, phases = [], []
    for phase, slot, begin, end in sorted(spans, key=lambda entry: entry[2]):
        begin += offset
        end += offset
        if phase == "gc":
            # Parallel capabilities can record the same pause.
            if gc and gc[-1][1] >= begin:
                gc[-1][1] = max(end, gc[-1][1])
            else:
                gc.append([begin, end])
        elif phase.startswith(("validate.", "prepare.")):
            phases.append([begin, end, slot, phase])
    return dict(events=marks, phases=phases, gc=gc)


def collect(root):
    run = read(root / "run.json")
    snapshots = read(root / "snapshots.json")
    forged = {}
    run["traces"] = {
        s + role: trace(root / (s + role), forged, run["start"])
        for s in SITES
        for role in "pr"
    }
    run["forged"] = forged
    run["pools"] = [
        {k: v["stakeSet"] for k, v in s["pools"].items()} for s in snapshots.values()
    ]
    run["active"] = [s["total"]["stakeSet"] for s in snapshots.values()]
    run["stakeRoots"] = [distribution(s).hex() for s in snapshots.values()]
    branches = {}
    for site, tip in run["tips"].items():
        branch = audit(
            root / (site + "r/db"), tip, run["magic"], run["epochSlots"], snapshots
        )
        key = tip["hash"]
        if key in branches and branches[key] != branch:
            raise ValueError("disconnected relay store")
        branches[key] = branch
    run["branches"] = branches
    return run


def pack(folder: Path, work: Path, fixture: Path):
    folder.mkdir(parents=True, exist_ok=True)
    save(folder / "ids.json.gz", read(fixture / "ids.json"))
    (folder / "payments.cbor.gz").write_bytes(
        gzip.compress((fixture / "payments.cbor").read_bytes(), mtime=0)
    )
    for label in ORDER:
        save(folder / f"{label}.json.gz", collect(work / label))
