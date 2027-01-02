"""Compare pinned node trace intervals with dedicated monotonic clocks on a private chain."""

import argparse
import calendar
from contextlib import ExitStack
from datetime import datetime
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import time

import cbor2

from election_trial import MAGIC, decode_block, ordered, require
from cluster import events, generate, node, ports, query, read, wait_for, write
from integrated import DATA
import phases
from testnet import PUSH
import v2_capacity as capacity
from v2_replay import digest, ROOT
from workload import network, populate

OUTPUTS, SLOT_MS, HEAP, LEAD = 150_000, 5, 1536, 20
ROLES = ("producer", "relay")
EPOCH = 20 * capacity.K
FORGE, READY, LEADER = "TraceForgedBlock", "TraceForgingMempoolSnapshot", "TraceNodeIsLeader"
VALID = "ValidCandidate"
PATCH = ROOT / "readiness/node-clock.patch"


def utc_ns(value):
    """Parse machine log UTC exactly, including GHC's variable number of fractional digits."""
    match = re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,12}))?Z", value)
    require(match, "unexpected UTC timestamp")
    second = calendar.timegm(datetime.fromisoformat(match[1]).timetuple())
    return second * 10**9 + int((match[2] or "").ljust(9, "0")[:9])


def public_events(folder):
    # Retain only public block references and clocks. RTS metadata includes private paths.
    trace = []
    for row in events(folder / "events.jsonl"):
        data = row["data"]
        kind = data.get("kind")
        require(kind not in ("TraceForgedInvalidBlock", "InvalidBlock", "TraceDidntAdoptBlock"),
                "failed block in calibration")
        if kind in (LEADER, READY):
            fields = [data["slot"]]
        elif kind == FORGE:
            fields = [data["slot"], data["block"]]
        elif kind == PUSH:
            fields = [data[k] for k in ("startingBlock", "currentBlock", "targetBlock")]
        elif kind == VALID and row["ns"].startswith("ChainDB.AddBlockEvent."):
            fields = [data["block"]]
        else:
            continue
        trace.append([kind, utc_ns(row["at"]), row["thread"], *fields])
    markers = []
    list(phases.events((folder / "node.eventlog").read_bytes(), node_clocks=markers))
    return dict(log=trace, markers=markers)


def trial(binary, cli, seed, details, root, *, security=capacity.K, relay_binary=None):
    require(security in (500, capacity.K), "unregistered clock experiment")
    weights = read(DATA / "weights.json")
    network(seed, seed, root, MAGIC, k=security, slot=SLOT_MS / 1000, start=int(time.time())+LEAD)
    template = read(root / "shelley-genesis.json")
    if security != capacity.K:
        # Keep epoch length and snapshot interval fixed in the stock timing control.
        require(digest(binary) == capacity.NODE_SHA256, "use stock only for the shifted window")
        template["epochLength"] = EPOCH
        write(root / "shelley-genesis.json", template)
    genesis = capacity.seed_outputs(root, OUTPUTS, stream=True)
    settings = read(root / "config.json")
    settings["LedgerDB"]["Snapshots"]["SnapshotInterval"] = EPOCH
    write(root / "config.json", settings)
    funds = root / "funds.json"
    record = dict(binary=digest(binary), cli=digest(cli), traffic=digest(capacity.TRAFFIC),
                  genesis=genesis, template=template, snapshots={}, settings=settings,
                  fundsBytes=funds.stat().st_size, fundsSha256=digest(funds))
    usage = {}
    producer, relay = ports(2)
    start = time.monotonic_ns()
    with ExitStack() as stack:
        def launch(role, port, peers, pool=None):
            tool = relay_binary if role == "relay" and relay_binary else binary
            return stack.enter_context(node(tool, seed, root, role, port, peers, pool, ipc=True,
                                            usage=usage, eventlog=True, heap_mib=HEAP, shutdown_timeout=120))
        peer = launch("relay", relay, [producer])
        log = launch("producer", producer, [], 1)
        record["probes"] = capacity.sample_outputs(cli, log, OUTPUTS, weights, magic=MAGIC)
        record["peerProbes"] = capacity.sample_outputs(cli, peer, OUTPUTS, weights, magic=MAGIC)
        record["startupToProbesNs"] = time.monotonic_ns() - start
        end = capacity.drive(cli, seed, details, log, record, LEAD)
        wait_for(lambda: (query(cli, peer, MAGIC, "tip").get("slot") or 0) >= end, 120, "relay catchup")
    record.update(peakKiB=usage["producer"].ru_maxrss, relayPeakKiB=usage["relay"].ru_maxrss,
                  clocks={role: public_events(root / role) for role in ROLES})
    for role, field in zip(ROLES, ("chain", "received"), strict=True):
        record[field] = [bytes(r[4]) for r in ordered(root, role) if r[1][1] <= end]
    require(record["binary"] == digest(binary) and record["cli"] == digest(cli), "changed tools")
    return record


def utc_index(log, last):
    index = {}
    for kind, timestamp, tid, *fields in log:
        if kind in (LEADER, READY):
            slot, = fields
            key = None
        elif kind == FORGE:
            slot, key = fields
        else:
            require((kind == PUSH and len(fields) == 3) or (kind == VALID and len(fields) == 1),
                    "unknown trace point")
            key, slot = fields[0].split("@")
            slot = int(slot)
            require(all(f == fields[0] for f in fields), "batch validation has no per-block UTC end")
        if slot <= last:
            event = kind, slot, key
            require(event not in index, "duplicate UTC event")
            index[event] = timestamp, tid
    return index


def monotonic_index(messages, last):
    index = {}
    for message in messages:
        tag, mode, raw_slot, key, first, second, third = message.split()
        slot = int(raw_slot)
        require(tag == "ccclock" and re.fullmatch("[a-f0-9]{64}", key), "unexpected eventlog marker")
        if slot > last:
            continue
        if mode == "forge":
            record = [int(first), int(second), int(third)]
        else:
            require(mode in ("apply", "resolve") and third == "ok", "reapplication or failed validation")
            record = [mode, int(first), int(second)]
        event = mode == "forge", slot, key
        require(event not in index, "duplicate monotonic event")
        index[event] = record
    return index


def samples(blocks, clocks, instrumented):
    """Join clocks to canonical headers, independent of the RTS capability flush order."""
    last = blocks[-1][0]
    logs = {role: utc_index(clocks[role]["log"], last) for role in ROLES}
    markers = {role: monotonic_index(clocks[role]["markers"], last) for role in ROLES}

    def utc(role, slot, key, kinds):
        points = [(kind, slot, None if kind in (READY, LEADER) else key) for kind in kinds]
        require(all(point in logs[role] for point in points), "missing UTC event for block")
        entries = [logs[role].pop(point) for point in points]
        require(len({tid for _, tid in entries}) == 1, "UTC interval spans multiple threads")
        return [timestamp for timestamp, _ in entries]

    series = []
    for slot, key, count in blocks:
        row = [slot, key, count, *utc("producer", slot, key, (LEADER, READY, FORGE))]
        for role in ROLES:
            row += utc(role, slot, key, (PUSH, VALID))
        if instrumented:
            for role, forge in (("producer", True), ("producer", False), ("relay", False)):
                point = forge, slot, key
                require(point in markers[role], "missing monotonic event for block")
                row += markers[role].pop(point)
        series.append(row)
    require(not any(logs.values()) and not any(markers.values()), "unexpected clock samples")
    return series


def distribution(values):
    ordered = sorted(values)
    return dict(p50=ordered[(len(values)-1)//2], p99=ordered[(99*len(values)-1)//100],
                maximum=ordered[-1], overOneMs=sum(n > 1_000_000 for n in values))


def intervals(rows, instrumented):
    """Keep the complete signed sample, including slow blocks, epochs and startup."""
    from collections import defaultdict
    values = defaultdict(list)
    seen, last, epochs = set(), -1, []
    previous = [0, 0, 0]
    by_reference = dict(producer=0, relay=0)
    for row in rows:
        require(len(row) == (19 if instrumented else 10), "wrong clock columns")
        slot, key, count, leader, ready, forged, pushed, valid, arrived, adopted, *extra = row
        require(re.fullmatch("[0-9a-f]{64}", key) and key not in seen
                and type(slot) is int and last < slot and type(count) is int and count >= 0,
                "repeated or misordered block")
        seen.add(key)
        last = slot
        epoch = slot // EPOCH
        if epoch == len(epochs):
            epochs.append(dict(first=len(seen)-1, blocks=0, transactions=0))
        require(epoch == len(epochs)-1, "skipped epoch")
        epochs[-1]["blocks"] += 1
        epochs[-1]["transactions"] += count
        require(all(type(t) is int for t in row[3:10]) and 0 < leader < ready < forged
                and forged < pushed < valid and forged < arrived < adopted, "invalid UTC interval")
        values["utcForge"].append(forged-ready)
        values["utcFromLeader"].append(forged-leader)
        values["utcLocalValidation"].append(valid-pushed)
        values["utcRelayValidation"].append(adopted-arrived)
        if instrumented:
            begin, signing, end, local, a, b, peer, c, d = extra
            require(all(type(t) is int for t in (begin, signing, end, a, b, c, d))
                    and previous[0] < begin < signing < end < a < b and end < c < d
                    and previous[1] < a and previous[2] < c, "overlapping monotonic intervals")
            previous = [end, b, d]
            for role, path in zip(ROLES, (local, peer), strict=True):
                require(path in ("apply", "resolve"), "unexpected validation path")
                by_reference[role] += path == "resolve"
            for name, cost in (("forge", end-begin), ("assemble", end-signing),
                               ("prepare", signing-begin), ("localValidation", b-a),
                               ("relayValidation", d-c)):
                values[name].append(cost)
            values["forgeMinusUtc"].append(end-begin-(forged-ready))
            values["utcMinusRelay"].append(adopted-arrived-(d-c))
    require(rows, "empty calibration")
    return dict(epochs=epochs, byReference=by_reference if instrumented else None,
                ns={k: distribution(v) for k, v in values.items()})


ORDER = ("stock", "candidate-clocked", "stock-clocked", "candidate")
SITES = ["238f7f05f84d11d3fbcb6e99c2107ff6b73e2d536a1c43454670b076c68dec8e",
         "cc664fd74be32f7b1ec96dfe1126fd80d293b76b1ed37242ac0debfebe772261"]
RETAINED = ROOT / "results/qualification/clocks"


def identities(stock, candidate):
    from allocation import build_info
    from v2_bounds import bind_builds

    info, metadata = {}, {}
    for arm, folder in (("stock", stock), ("candidate", candidate)):
        sites = [line.split()[0] for line in (folder / "clock.sites").read_text().splitlines()]
        require(sites == SITES, "wrong diagnostic clock sources")
        for exe in ("honest", "clocked"):
            label = arm + ("-clocked" if exe == "clocked" else "")
            plan = folder / (exe+".plan.json")
            info[label] = dict(binary=digest(folder / exe), plan=digest(plan))
            metadata[label] = build_info(plan)
        require(metadata[arm] == metadata[arm+"-clocked"], "instrumentation changed package plan")
    bind_builds(dict(builds={k: info[k] for k in ("stock", "candidate")}), stock, candidate)
    return info


def check_builds(builds):
    reference = read(ROOT / "results/qualification/combined.json")["manifest"]["tools"]["build"]
    require(set(builds) == set(ORDER) and len({v["binary"] for v in builds.values()}) == len(ORDER)
            and builds["candidate"] == reference["candidate"]
            and all(builds[arm]["plan"] == builds[arm+"-clocked"]["plan"]
                    for arm in ("stock", "candidate"))
            and all(set(v) == {"binary", "plan"} and all(re.fullmatch("[0-9a-f]{64}", h)
                    for h in v.values()) for v in builds.values()), "wrong clock experiment builds")


def audit(record, arm, *, security=capacity.K):
    signed = arm.startswith("candidate")
    require(security == capacity.K or (arm == "stock" and security == 500
            and record["binary"] == capacity.NODE_SHA256), "unregistered clock profile")
    settings = record["settings"]["LedgerDB"]["Snapshots"]
    require(settings == dict(SnapshotInterval=EPOCH, RateLimit=1, NumOfDiskSnapshots=2,
                             MinDelay=0, MaxDelay=0), "different snapshot setting")
    require(record["cli"] == capacity.CLI_SHA256 and record["probes"] == record["peerProbes"]
            and record["chain"] == record["received"] and len(record["chain"]) == capacity.BATCHES + 9
            and record["peakKiB"] > 0 and record["relayPeakKiB"] > 0, "wrong calibration network")
    capacity.regenerate(record, OUTPUTS)
    summary = capacity.audit_chain(record, signed=signed, heap=HEAP, lead=LEAD,
                                   slot_ms=SLOT_MS, outputs=OUTPUTS, k=security)
    blocks = []
    for raw in record["chain"]:
        body, key, ids = decode_block(raw, missing=not signed)
        blocks.append((body[1], key.hex(), len(ids)))
    rows = samples(blocks, record["clocks"], arm.endswith("-clocked"))
    summary.update(relayPeakKiB=record["relayPeakKiB"],
                   demandSha256=sha256(cbor2.dumps(record["batches"])).hexdigest(),
                   seriesSha256=sha256(cbor2.dumps(rows)).hexdigest())
    return summary, rows


def checked(summary, series, builds):
    check_builds(builds)
    require(list(summary) == list(series) == list(ORDER), "changed calibration order")
    require(len({r["demandSha256"] for r in summary.values()}) == 1
            and len({r["fundsSha256"] for r in summary.values()}) == 1
            and len({r["genesis"] for r in summary.values()}) == len(ORDER),
            "different payments, initial funds or repeated genesis")
    result = {}
    for arm in ORDER:
        run, rows = summary[arm], series[arm]
        signed = arm.startswith("candidate")
        require(sha256(cbor2.dumps(rows)).hexdigest() == run["seriesSha256"], "changed clock rows")
        require(run["binary"] == builds[arm]["binary"] and run["cli"] == capacity.CLI_SHA256
                and run["traffic"] == digest(capacity.TRAFFIC) and run["outputs"] == OUTPUTS
                and run["epochLength"] == EPOCH and run["slotMs"] == SLOT_MS
                and run["networkMagic"] == MAGIC and run["heapLimitMiB"] == HEAP
                and run["signedCommitments"] is signed and run["pools"] == 2875
                and run["blocks"] == len(rows) == capacity.BATCHES + 9
                and run["transactions"] == 8919 and run["scripts"] == 2230
                and run["rejection"] == "PlutusV2 evaluation failed"
                and rows[-1][1] == run["tip"] and rows[-1][0] == run["lastSlot"],
                "wrong arm, workload or terminal block")
        data = intervals(rows, arm.endswith("-clocked"))
        epochs = data["epochs"]
        require(len(epochs) == len(run["perEpoch"]) >= 3 and len(run["roots"]) == len(epochs)+1
                and run["roots"][0] == run["roots"][1] != run["roots"][2]
                and sum(e["transactions"] for e in epochs) == 8919
                and sum(e["scripts"] for e in run["perEpoch"]) == 2230
                and all((e["blocks"], e["transactions"]) == (p["blocks"], p["transactions"])
                        for e, p in zip(epochs, run["perEpoch"], strict=True)), "wrong calibration coverage")
        if signed:
            require(len(run["boundaryProofs"]) == len(epochs) and all(
                p["roots"] == run["roots"][i:i+2] and p["valid"] == 5750 and p["rejected"] == 40250
                for i, p in enumerate(run["boundaryProofs"])), "wrong calibration proofs")
        result[arm] = data
    return result


def pilot(folder, tools=None):
    """A local check of coverage without any compiler or instrumented binary."""
    import zstandard
    path = folder / "pilot.cbor.zst"
    if tools:
        binary, cli = (p.resolve() for p in tools)
        require(digest(binary) == capacity.NODE_SHA256 and digest(cli) == capacity.CLI_SHA256,
                "expected the Linux stock release")
        folder.mkdir()
        with TemporaryDirectory() as tmp:
            seed = Path(tmp) / "seed"
            generate(cli, seed, magic=MAGIC)
            details = populate(seed, read(DATA / "weights.json"))
            record = trial(binary, cli, seed, details, Path(tmp) / "stock")
        summary, rows = audit(record, "stock")
        path.write_bytes(zstandard.ZstdCompressor().compress(cbor2.dumps([summary, rows])))
    summary, rows = cbor2.loads(zstandard.ZstdDecompressor().decompress(path.read_bytes()))
    require(summary["binary"] == capacity.NODE_SHA256 and summary["cli"] == capacity.CLI_SHA256
            and summary["signedCommitments"] is False and summary["outputs"] == OUTPUTS
            and summary["blocks"] == len(rows) == 1033 and summary["scripts"] == 2230
            and summary["transactions"] == sum(row[2] for row in rows) == 8919
            and summary["seriesSha256"] == sha256(cbor2.dumps(rows)).hexdigest()
            and summary["tip"] == rows[-1][1], "changed pilot")
    return intervals(rows, False)


def collect(folder, stock, candidate, cli):
    builds = identities(stock, candidate)
    check_builds(builds)
    require(digest(cli) == capacity.CLI_SHA256, "unrecognized CLI")
    folder.mkdir()
    write(folder / "builds.json", builds)
    with TemporaryDirectory() as tmp:
        seed = Path(tmp) / "seed"
        generate(cli, seed, magic=MAGIC)
        details = populate(seed, read(DATA / "weights.json"))
        for arm in ORDER:
            directory = candidate if arm.startswith("candidate") else stock
            binary = directory / ("clocked" if arm.endswith("-clocked") else "honest")
            print("Measuring", arm, builds[arm], flush=True)
            record = trial(binary, cli, seed, details, Path(tmp) / arm)
            # Only the public chain, logs stripped to clocks and the genesis inputs.
            with gzip.GzipFile(folder / (arm + ".cbor.gz"), "wb", compresslevel=1, mtime=0) as stream:
                cbor2.dump(record, stream)
            del record
    require(builds == identities(stock, candidate) and digest(cli) == capacity.CLI_SHA256,
            "tools changed in calibration")


def restore(folder, create=False):
    import base64
    import zstandard

    builds = read(folder / "builds.json")
    check_builds(builds)
    reports, series = {}, {}
    for arm in ORDER:
        path = folder / (arm + ".cbor.gz")
        with gzip.open(path, "rb") as stream:
            report, series[arm] = audit(cbor2.load(stream), arm)
        reports[arm] = report | dict(archive=digest(path))
    result = checked(reports, series, builds)
    summary = dict(clockPatch=digest(PATCH), sites=SITES, builds=builds, runs=reports, results=result)
    if create:
        write(folder / "summary.json", summary)
        blob = zstandard.ZstdCompressor(level=6).compress(cbor2.dumps(series))
        (folder / "clocks.cbor.zst").write_bytes(blob)
        for name in ("clocks.cbor.zst", "summary.json"):
            data = (folder / name).read_bytes()
            if name.endswith("json"):
                data = zstandard.ZstdCompressor().compress(data)
            payload = base64.b64encode(data).decode()
            for i in range(0, len(payload), 2048):
                print("Clock series", name, i, payload[i:i+2048])
    require(summary == retained(folder), "clock recheck differs")
    return summary


def retained(folder):
    import zstandard

    summary = read(folder / "summary.json")
    packed = (folder / "clocks.cbor.zst").read_bytes()
    series = cbor2.loads(zstandard.ZstdDecompressor().decompress(packed))
    require(summary["clockPatch"] == digest(PATCH) and summary["sites"] == SITES,
            "different timing patch")
    require(checked(summary["runs"], series, summary["builds"]) == summary["results"],
            "clock statistics disagree")
    print("Clock receipts", digest(folder / "summary.json"), sha256(packed).hexdigest())
    for arm, data in summary["results"].items():
        print(arm, "p99 ns", {name: v["p99"] for name, v in data["ns"].items()})
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=RETAINED)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--run", type=Path, nargs=3, metavar=("UPSTREAM", "V2", "CLI"))
    mode.add_argument("--recheck", action="store_true", help="reprocess the original four chain archives")
    mode.add_argument("--pilot", action="store_true", help="verify the retained stock coverage pilot")
    mode.add_argument("--run-pilot", type=Path, nargs=2, metavar=("NODE", "CLI"))
    args = parser.parse_args()
    if args.run:
        collect(args.folder, *(p.resolve() for p in args.run))
    if args.pilot or args.run_pilot:
        print(json.dumps(pilot(args.folder, args.run_pilot), indent=2))
    elif args.run or args.recheck:
        restore(args.folder, create=bool(args.run))
    else:
        retained(args.folder)
