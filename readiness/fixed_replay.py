"""Validate identical signed block files with two v2 builds and their instrumented copies."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import platform
import re
import shutil
from tempfile import TemporaryDirectory
import time

import cbor2
import zstandard

import fixed_inputs as inputs
from clock_analysis import crossings, window
from cluster import events, node, ports, query, read, wait_for, write
from election_trial import MAGIC, require
import forecast_trial as trial
import phases
import v2_clock as clock
from v2_replay import PIN, CODEC, CODEC_PATH, MODULE_PATH, digest

OUT = inputs.OUT / "replay"
FILES = ("runs.cbor.zst", "summary.json")
HEAP = 10000
ORIGINAL, VARIANT, METER, ALT = "honest", "stream", "clocked", "stream-clocked"
METERS = (METER, ALT)
ORDER = (ORIGINAL, VARIANT, ALT, METER, METER, ALT, VARIANT, ORIGINAL)
TARGETS = (*inputs.SMALL, inputs.FULL)
SITES = ("consensus/ouroboros-consensus-diffusion/src/ouroboros-consensus-diffusion/Ouroboros/Consensus/NodeKernel/Forge.hs",
         "consensus/ouroboros-consensus/src/ouroboros-consensus/Ouroboros/Consensus/Storage/LedgerDB/Forker.hs")
BEGIN = "Follower.StartedInitChainSelection"
END = "Follower.InitialChainSelected"
EVENTS = {BEGIN, END, clock.VALID, clock.PUSH, "OpenedImmutableDB", "ReplayFromGenesis",
          "ShutdownRequested", "DBClosed",
          "ReplayFromSnapshot", "TraceOpenEvent.ClosedDB", "OpenedVolatileDB", "TookSnapshot"}


def schedule(name):
    require(name in TARGETS, "unknown input schedule")
    # Reverse both adjacent orders in the second half. Give the two small
    # histories opposite starting arms. Reopen each first full-size DB with
    # the other uninstrumented binary before continuing with fresh databases.
    swap = {ORIGINAL: VARIANT, VARIANT: ORIGINAL, METER: ALT, ALT: METER}
    for i, exe in enumerate(ORDER):
        exe = swap[exe] if name == VARIANT else exe
        yield i, exe, None
        if name == inputs.FULL and i < 2:
            yield i, swap[exe], exe


def bindings(folder, cli, stock):
    tools = trial.tools(folder, cli, stock)
    result = dict(tools=tools, overlay=digest(clock.PATCH), meters={})
    for exe in METERS:
        result["meters"][exe] = {k:digest(folder/(exe+suffix)) for k,suffix in
                                  (("binary",""),("plan",".plan.json"),("receipt",".inputs"))}
    check_bindings(result)
    return result


def check_bindings(result):
    tools = result["tools"]
    trial.check_tools(tools)
    require(tools == read(trial.OUT/"summary.json")["tools"]
            and result["overlay"] == digest(clock.PATCH), "different fixed replay binaries")
    meters = result["meters"]
    require(set(meters) == set(METERS) and len({tools["binary"],tools["stream"],
            *(m["binary"] for m in meters.values())}) == 4, "reused executable")
    original = read(clock.RETAINED/"summary.json")["builds"]["candidate-clocked"]
    require(meters[METER]["binary"] == original["binary"], "different calibration observer")
    for exe, identity in meters.items():
        module = PIN if exe == METER else tools["patch"]["moduleSha256"]
        rows = [(CODEC, CODEC_PATH), (module, MODULE_PATH), *zip(clock.SITES, SITES, strict=True),
                (identity["binary"], exe), (identity["plan"], exe+".plan.json")]
        receipt = "".join(f"{value}  {name}\n" for value,name in rows).encode()
        require(identity["plan"] == tools["plan"] and identity["receipt"] == sha256(receipt).hexdigest(),
                "unmatched clock observer")


def executable(builds, exe):
    return builds["meters"][exe]["binary"] if exe in METERS else trial.binary(builds["tools"], exe)


def snapshot(db):
    candidates = [p for p in (db/"ledger").iterdir() if p.is_dir() and p.name.isdigit()]
    require(candidates, "no transferable snapshot")
    chosen = max(candidates, key=lambda p:int(p.name))
    return dict(slot=int(chosen.name), files={k:digest(chosen/k) for k in ("state","tables","meta")})


def retained_events(log):
    result = []
    for row in events(log):
        data = row["data"]
        kind = data.get("kind")
        require(kind not in ("InvalidBlock", "InvalidSnapshot", "TraceForgedInvalidBlock"), "invalid replay")
        if kind in EVENTS:
            result.append([clock.utc_ns(row["at"]), row["thread"], data])
    return result


def heap_stats(stderr):
    text = stderr.read_text()
    def value(label):
        matches = re.findall(r"^\s*([0-9,]+) bytes " + label, text, re.M)
        require(len(matches) == 1, "missing RTS statistic "+label)
        return int(matches[0].replace(",", ""))
    return dict(allocated=value("allocated in the heap"), copied=value("copied during GC"),
                maximumResidency=value("maximum residency"))


def execute(binary, cli, root, record, label, reopen, handoff):
    db = root/"peer/db"
    incoming = snapshot(db) if reopen else None
    if not reopen:
        (db/"volatile").mkdir(parents=True)
        (db/"protocolMagicId").write_text(str(MAGIC))
        (db/"volatile/blocks-0.dat").write_bytes(b"".join(record["chain"]))
    else:
        for name in ("events.jsonl","stderr","node.eventlog"):
            (db.parent/name).unlink()
    usage, status = {}, {}
    marker = db/"clean"
    clean = [marker.is_file()]
    tool = digest(binary)
    start = time.monotonic_ns()
    try:
        with node(binary, None, root, "peer", ports(1)[0], [], heap_mib=HEAP, ipc=True, usage=usage,
                  startup_timeout=900, shutdown_timeout=300, eventlog=True, exit_codes=status) as log:
            ready = time.monotonic_ns()
            tip = query(cli, log, MAGIC, "tip")
            queried = time.monotonic_ns()
            clean.append(marker.is_file())
            stake = query(cli, log, MAGIC, "stake-snapshot", "--all-stake-pools")
            require(stake == record["snapshots"][3], "wrong final stake distribution")
            if handoff:
                # Do not depend on the CLI call outlasting the immutable copy.
                wait_for(lambda: any((db/"ledger").glob("[0-9]*/meta")), 240, "handoff snapshot")
            before_exit = query(cli, log, MAGIC, "tip")
        clean.append(marker.is_file())
    except Exception:
        err = db.parent/"stderr"
        if err.exists():
            print(err.read_text()[-750:], flush=True)
        raise
    require(tool == digest(binary), "node changed during replay")
    markers = []
    list(phases.events((db.parent/"node.eventlog").read_bytes(), node_clocks=markers))
    tip_keys = ("epoch","era","block","hash","slot")
    return dict(exe=label, binary=tool, reopen=reopen, incoming=incoming,
                outgoing=snapshot(db) if handoff else None, readyNs=ready-start,
                tipNs=queried-start, peakKiB=usage["peer"].ru_maxrss, **heap_stats(db.parent/"stderr"),
                tip={k:tip[k] for k in tip_keys}, beforeExit={k:before_exit[k] for k in tip_keys},
                clean=clean, exitCode=status["peer"],
                snapshot=inputs.snapshot_hash(stake), events=retained_events(log), markers=markers)


def point(item):
    slot, key, _ = item
    return f"{key}@{slot}"


def summary(row, points, expected, first, instrumented, *, stock=False):
    """Recover the full suffix. One ValidCandidate event cannot end each push."""
    require(row["tip"] == dict(block=len(points)-1, epoch=3, era="Conway", hash=points[-1][1],
                               slot=points[-1][0]) and row["snapshot"] == expected["snapshot"],
            "wrong final tip or stake snapshot")
    if stock:
        # Separate pilots recorded only time to socket or only time to query.
        require(row["binary"] == inputs.pair.NODE_SHA256 and not instrumented
                and (row["readyNs"] is None if first else row["tipNs"] is None)
                and (row["tipNs"] if first else row["readyNs"]) > 0, "wrong stock control")
    else:
        require(row["tipNs"] > row["readyNs"] > 0, "missing startup observation")
        require(row.get("beforeExit") == row["tip"] and row.get("clean") == [bool(first), False, True]
                and type(row.get("exitCode")) is int and row["exitCode"] == 0, "incomplete shutdown")
    require(all(type(row[k]) is int and row[k] > 0 for k in ("peakKiB","allocated","copied","maximumResidency")),
            "missing process observation")
    log = row["events"]
    kinds = [d["kind"] for _,_,d in log]
    counts = Counter(kinds)
    for k in ("OpenedImmutableDB","OpenedVolatileDB", BEGIN, END, clock.VALID):
        require(counts[k] == 1, "missing or duplicate "+k)
    def event(kind):
        return log[kinds.index(kind)][2]
    immutable = event("OpenedImmutableDB")["immtip"]
    require(event("OpenedVolatileDB")["maxSlotNo"] == f"MaxSlotNo (SlotNo {points[-1][0]})",
            "missing volatile input")
    if first:
        prev = points[first-1]
        require(immutable == dict(kind="BlockPoint", headerHash=prev[1], slot=prev[0])
                and counts["ReplayFromSnapshot"] == 1 and not counts["ReplayFromGenesis"],
                "failed handoff or fallback to genesis")
        restore = event("ReplayFromSnapshot")
        index = row["incoming"]["slot"]
        key, = [h for slot,h,_ in points[:first] if slot == index]
        require(restore["snapshot"]["snapshot"] == f"DiskSnapshot {{dsNumber = {index}, dsSuffix = Nothing}}"
                and restore["tip"] == f"ReplayStart (Point (At (Block {{blockPointSlot = SlotNo {index}, blockPointHash = {key}}})))",
                "unmatched restored snapshot")
    else:
        require(immutable == dict(kind="GenesisPoint") and counts["ReplayFromGenesis"] == 1
                and not counts["ReplayFromSnapshot"] and row["incoming"] is None, "unexpected initial ledger")
    history = points[first:]
    events_in_order = [e for e in log if e[2]["kind"] in (BEGIN,clock.PUSH,clock.VALID,END)]
    require([d["kind"] for _,_,d in events_in_order] == [BEGIN]+[clock.PUSH]*len(history)+[clock.VALID,END]
            and len({tid for _,tid,_ in events_in_order}) == 1, "incomplete selection trace")
    start, *pushes, valid, stop = events_in_order
    for (_,_,data), point_row in zip(pushes, history, strict=True):
        require(data == dict(kind=clock.PUSH, startingBlock=point(history[0]), targetBlock=point(history[-1]),
                             currentBlock=point(point_row)), "wrong ledger push")
    require(valid[2]["block"] == point(history[-1])
            and all(a[0] < b[0] for a,b in zip(events_in_order,events_in_order[1:])),
            "wrong validation end or unordered timestamps")
    # Original pilots have no exit code or marker history. New observations
    # require both even if the final asynchronous trace made it to disk.
    closed = "TraceOpenEvent.ClosedDB"
    require(counts[closed] == 1 if stock else counts[closed] <= 1, "missing or duplicate close")
    if counts[closed]:
        require(event(closed)["tip"] == dict(kind="BlockPoint", slot=points[-1][0],
                headerHash=points[-1][1]), "wrong closed tip")
    result = dict(first=first, count=len(history), closedEvent=bool(counts[closed]), selectionNs=stop[0]-start[0],
                  pushToValidNs=valid[0]-pushes[0][0],
                  **{k:row[k] for k in ("peakKiB","allocated","copied","maximumResidency","tipNs","readyNs")})
    if not instrumented:
        require(not row["markers"], "unexpected clock observer")
        return result
    markers = clock.monotonic_index(row["markers"], history[-1][0])
    durations = []
    last = 0
    for slot,key,_ in history:
        mode, begin, end = markers.pop((False,slot,key), (None,0,0))
        require(mode == "resolve" and last < begin < end, "missing, overlapping or unverified block")
        durations.append(end-begin)
        last = end
    boundaries = crossings(history, -1)[1:]
    require(not first and not markers and len(row["markers"]) == len(history) and len(boundaries) == 3,
            "unmatched clock coverage")
    slowest = sorted(range(len(history)), key=durations.__getitem__, reverse=True)
    ranks = {key:rank for rank,key in enumerate(slowest,1)}
    def observation(i):
        slot, _, count = history[i]
        return dict(height=i, slot=slot, transactions=count, durationNs=durations[i], rank=ranks[i])
    force = crossings(history, 2*window(700))
    return result | dict(validationNs=clock.distribution(durations), sumNs=sum(durations),
                         boundaries=list(map(observation, boundaries)), firstAfterForce=list(map(observation, force)),
                         tail=list(map(observation, slowest[:len(history)//100+1])))


def stock_control():
    points, info = inputs.identify(inputs.STOCK, inputs.unpack(inputs.STOCK))
    rows = zstandard.ZstdDecompressor().decompress((inputs.OUT/"stock.cbor.zst").read_bytes())
    fresh, restored = cbor2.loads(rows)
    checked_snapshot(fresh, restored["incoming"], points)
    return [summary(r, points, info, first, False, stock=True)
            for r,first in ((fresh,0),(restored,333))]


def checked_snapshot(row, outgoing, points):
    require(outgoing and set(outgoing["files"]) == {"state","tables","meta"}
            and all(re.fullmatch("[0-9a-f]{64}", key) for key in outgoing["files"].values()),
            "missing migration snapshot")
    slot = outgoing["slot"]
    key, = [key for s,key,_ in points[:333] if s == slot]
    require(any(d["kind"] == "TookSnapshot" and d["tip"] == f"RealPoint (SlotNo {slot}) {key}"
                and d["snapshot"]["snapshot"] == f"DiskSnapshot {{dsNumber = {slot}, dsSuffix = Nothing}}"
                and type(d["enclosedTime"]["edge"]) in (int,float) and d["enclosedTime"]["edge"] > 0
                for _,_,d in row["events"]), "snapshot was not completed")


def repeat_control(cli, binary):
    require(digest(cli) == inputs.pair.CLI_SHA256 and digest(binary) == inputs.pair.NODE_SHA256,
            "wrong stock tools")
    name = inputs.STOCK
    record = inputs.unpack(name)
    points, info = inputs.identify(name, record)
    with TemporaryDirectory() as tmp:
        root = Path(tmp)/"network"
        inputs.prepare(name, record, root)
        fresh = execute(binary, cli, root, record, name, None, True)
        checked_snapshot(fresh, fresh["outgoing"], points)
        restored = execute(binary, cli, root, record, name, name, False)
        require(fresh["outgoing"] == restored["incoming"], "changed stock snapshot")
        return [summary(row, points, info, first, False) for row,first in ((fresh,0),(restored,333))]


def checked_network(case, builds, name, *, regenerate=True):
    record = inputs.unpack(name)
    points, expected = inputs.identify(name, record)
    require(case["name"] == name and case["input"] == expected and
            record["template"]["activeSlotsCoeff"] == 0.99, "wrong replay source")
    config = case["config"]
    require(set(config) == {"config.json", *[k+"-genesis.json" for k in inputs.GENESIS]}
            and all(re.fullmatch("[0-9a-f]{64}", v) for v in config.values()), "missing configuration")
    if regenerate:
        with TemporaryDirectory() as tmp:
            require(inputs.prepare(name, record, Path(tmp)/"network") == config,
                    "different genesis or configuration")
    observations = []
    previous = None
    for row, (index,exe,reopen) in zip(case["rows"],schedule(name),strict=True):
        require(row["exe"] == exe and row["reopen"] == reopen
                and row["binary"] == executable(builds,exe), "wrong executable or order")
        outgoing = row["outgoing"]
        if name == inputs.FULL and index < 2 and not reopen:
            checked_snapshot(row, outgoing, points)
        else:
            require(outgoing is None, "unexpected handoff")
        if reopen:
            require(previous["exe"] == reopen and previous["outgoing"] == row["incoming"],
                    "different handoff source")
        stats = summary(row, points, expected, 333 if reopen else 0, exe in METERS)
        observations.append(dict(index=index, exe=exe, fromSnapshot=reopen, **stats))
        previous = row
    return dict(name=name, config=config, input=expected, observations=observations)


def collect(folder, build, cli, stock):
    ids = bindings(build, cli, stock)
    cpu = next((s.split(":",1)[1].strip() for s in Path("/proc/cpuinfo").read_text().splitlines()
                if s.startswith("model name")), None)
    data = dict(builds=ids, networks=[], host=dict(cpu=cpu, kernel=platform.release(),
                                                 arch=platform.machine()), heapLimitMiB=HEAP)
    for name in TARGETS:
        record = inputs.unpack(name)
        points, expected = inputs.identify(name, record)
        with TemporaryDirectory() as tmp:
            base = Path(tmp)/"network"
            config = inputs.prepare(name, record, base)
            rows = []
            for i,exe,reopen in schedule(name):
                # Node configuration is resolved one level above the peer directory.
                # Preserve the entire cleanly closed database only for a handoff.
                if not reopen and (base/"peer").exists():
                    shutil.rmtree(base/"peer")
                require(all(digest(base/k) == h for k,h in config.items())
                        and digest(base/"funds.json") == expected["funds"], "changed genesis")
                transfer = name == inputs.FULL and i < 2 and not reopen
                print("Starting fixed", name, i, exe, "from", reopen or "genesis", flush=True)
                row = execute(build/exe, cli, base, record, exe, reopen, transfer)
                stats = summary(row, points, expected, 333 if reopen else 0, exe in METERS)
                print("Fixed run", name, exe, stats, flush=True)
                rows.append(row)
            case = dict(name=name, input=expected, config=config, rows=rows)
            checked_network(case, ids, name, regenerate=False)
            data["networks"].append(case)
    require(bindings(build, cli, stock) == ids, "changed builds")
    folder.mkdir()
    (folder/FILES[0]).write_bytes(inputs.compressed(cbor2.dumps(data)))


def check(folder, create=False):
    raw = (folder/FILES[0]).read_bytes()
    data = cbor2.loads(zstandard.ZstdDecompressor().decompress(raw))
    ids = data["builds"]
    check_bindings(ids)
    require(data["heapLimitMiB"] == HEAP, "different memory limit")
    results = [checked_network(case, ids, name) for case,name in zip(data["networks"], TARGETS, strict=True)]
    report = dict(builds=ids, heapLimitMiB=HEAP, host=data["host"], networks=results,
                  seriesSha256=sha256(raw).hexdigest())
    if create:
        write(folder/FILES[1], report)
        for name in FILES:
            inputs.emit(name, (folder/name).read_bytes())
    require(read(folder/FILES[1]) == report, "changed replay report")
    if folder.resolve() == OUT.resolve():
        evidence = read(folder/"evidence.json")
        require(evidence["conclusion"] == "success" and evidence["files"] ==
                {k:digest(folder/k) for k in FILES}, "different replay records")
    print("Fixed receipts", *(digest(folder/k) for k in FILES))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--run", type=Path, nargs=3, metavar=("BUILD","CLI","STOCK"))
    mode.add_argument("--stock-control", action="store_true")
    mode.add_argument("--repeat-control", type=Path, nargs=2, metavar=("CLI","STOCK"))
    args = parser.parse_args()
    if args.stock_control:
        print(json.dumps(stock_control(), indent=2))
    elif args.repeat_control:
        print(json.dumps(repeat_control(*(p.resolve() for p in args.repeat_control)), indent=2))
    else:
        if args.run:
            if not args.folder or args.folder.exists():
                parser.error("provide a fresh output directory")
            collect(args.folder, *(p.resolve() for p in args.run))
        check(args.folder or OUT, bool(args.run))
