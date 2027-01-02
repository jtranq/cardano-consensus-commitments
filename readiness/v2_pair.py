"""Run a full-size private producer and validating peer on one Linux host."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time

import cbor2

from candidate_network import MAINNET_OUTPUTS, sample_outputs, seed_outputs
from cluster import generate, node, ports, query, read, wait_for, write
from election_trial import MAGIC, decode_block, ordered, require
from integrated import DATA
from links import link
from linux_trial import digest
from scenarios import find_event
from script_workload import TRAFFIC
from testnet import timings
from v2_capacity import CLI_SHA256, K, NODE_SHA256, SLOT_MS, audit_chain, drive, regenerate
from workload import network, populate

HEAP = 6000
LEAD = 360
STOP = 96


def identity(binary, cli, signed):
    candidate = digest(binary)
    require(digest(cli) == CLI_SHA256, "different CLI")
    if signed:
        require(candidate != NODE_SHA256, "expected v2 node")
        return dict(binary=candidate, plan=digest(binary.with_name("honest.plan.json")))
    require(candidate == NODE_SHA256, "expected the stock release")
    return dict(binary=candidate)


def trial(binary, cli, work, signed, fault=None, *, rows=None, outputs=MAINNET_OUTPUTS,
          slot_ms=SLOT_MS, lead=LEAD, epoch_snapshots=False):
    build = identity(binary, cli, signed)
    producer_binary = binary
    if fault:
        require(signed and fault in ("missing", "incorrect"), "invalid negative control")
        producer_binary = binary.with_name("delayed-" + fault)
        build.update(control=fault, controlBinary=digest(producer_binary))
        require(build["controlBinary"] != build["binary"], "identical control and validator")
    weights = read(DATA / "weights.json")
    seed, root = work / "seed", work / "network"
    generate(cli, seed, magic=MAGIC)
    details = populate(seed, weights)
    traffic, probe_count = TRAFFIC, outputs
    if rows:
        import sustained
        require(not fault or rows == sustained.selection(True)[0], "wrong rejection trace")
        prepared = sustained.prepare(seed, details, rows)
        probe_count -= sum(row[3] for row in rows)
        traffic = sustained.HISTORY

    network(seed, seed, root, MAGIC, k=K, slot=slot_ms / 1000, start=int(time.time()) + lead)
    template = read(root / "shelley-genesis.json")
    genesis = seed_outputs(root, outputs, stream=True)
    if epoch_snapshots:
        require(not fault and rows and outputs == MAINNET_OUTPUTS and slot_ms == SLOT_MS
                and (not signed or rows == sustained.selection(extended=True)[0]),
                "snapshot diagnostic requires the full pair and a registered workload")
        path = root / "config.json"
        config = read(path)
        settings = config["LedgerDB"]["Snapshots"]
        require(settings == dict(SnapshotInterval=40, RateLimit=1, NumOfDiskSnapshots=2,
                                 MinDelay=0, MaxDelay=0), "unexpected snapshot defaults")
        settings["SnapshotInterval"] = K * 20
        write(path, config)
    inputs = root / "funds.json"
    record = dict(**build, cli=digest(cli), traffic=digest(traffic), genesis=genesis,
                  template=template, snapshots={}, fundsBytes=inputs.stat().st_size,
                  fundsSha256=digest(inputs))
    p, r = ports(2)
    usage, first, outage = {}, {}, {}

    def launch(name, port, peers, stats, pool=None):
        executable = producer_binary if name == "producer" else binary
        return node(executable, seed, root, name, port, peers, pool, ipc=True, usage=stats,
                    heap_mib=HEAP, startup_timeout=1200, shutdown_timeout=300)

    def tip(log):
        return query(cli, log, MAGIC, "tip")

    print("Launching two nodes", build, flush=True)
    began = time.monotonic_ns()
    with ExitStack() as stack:
        proxy, stats = stack.enter_context(link(p, 90.84, 0.17))
        peer = stack.enter_context(ExitStack())
        # The executor joins before either context closes. Cold restarts
        # must not block the workload driver at the first boundary.
        worker = stack.enter_context(ThreadPoolExecutor(max_workers=1))
        relay = worker.submit(peer.enter_context, launch("relay", r, [proxy], first))
        producer = stack.enter_context(launch("producer", p, [], usage, 1))
        relay_log = relay.result()
        record["probes"] = sample_outputs(cli, producer, probe_count, weights, magic=MAGIC)
        record["relayProbes"] = sample_outputs(cli, relay_log, probe_count, weights, magic=MAGIC)
        record["startupToProbesNs"] = time.monotonic_ns() - began
        print("Verified dormant outputs on both nodes", flush=True)
        resumed = None
        stop = sustained.STOP if rows else STOP
        resume_epoch = 1

        def observe(i, epoch):
            nonlocal resumed, resume_epoch
            if i == stop:
                outage["before"] = wait_for(lambda: tip(relay_log).get("block"), 90, "relay tip")
                peer.close()
                point = tip(producer)
                outage["stopped"] = point["block"]
                if rows:
                    resume_epoch = point["slot"] // (K * 20) + 1
                print("Relay down", outage, flush=True)
            if (epoch >= resume_epoch and resumed is None and "stopped" in outage
                    and (not rows or i >= outage["stopped"] + sustained.MIN_OFFLINE)):
                outage["offline"] = tip(producer)["block"]
                resumed = worker.submit(peer.enter_context, launch("relay", r, [proxy], usage))
                print("Restart requested", outage, flush=True)
            if resumed is not None and resumed.done() and "opened" not in outage:
                resumed.result()
                outage["opened"] = tip(producer)["block"]
                print("Relay socket reopened", outage, flush=True)

        if rows:
            end = sustained.drive(cli, producer, record, lead, None if fault else observe, prepared)
        else:
            end = drive(cli, seed, details, producer, record, lead, None if fault else observe)
        record["link"] = stats
        if fault:
            rejection = wait_for(lambda: find_event(relay_log, "InvalidBlock"), 120,
                                 "no late rejection", interval=1)
            final = tip(relay_log)
            record.update(invalidHash=rejection["block"]["hash"], error=str(rejection["error"]),
                          relayTip={k: final[k] for k in ("hash", "block", "slot")})
            print("Validator stopped at", record["relayTip"], flush=True)
        else:
            require(resumed is not None, "no relay restart")
            resumed.result()
            outage.setdefault("opened", tip(producer)["block"])

            def caught():
                t = tip(relay_log)
                return t if (t.get("slot") or 0) >= end else None

            final = wait_for(caught, 900, "relay did not catch up", interval=0.5)
            outage["after"] = final["block"]
            record["outage"] = outage
            print("Caught up", end, outage, flush=True)

    require(all(build[k] == v for k, v in identity(binary, cli, signed).items()), "changed build")
    for role, key in (("producer", "chain"), ("relay", "received")):
        trace = timings(root / role / "events.jsonl")
        limit = end
        if fault and role == "relay":
            # A volatile DB can contain unadopted blocks. Retain the selected
            # prefix and check every reported valid candidate against it.
            limit = record["relayTip"]["slot"]
            record["validated"] = sorted(set(trace["ValidCandidate"]) - {"genesis (origin)"})
        else:
            require(not trace["InvalidBlock"], "unexpected rejection")
        record[key] = [bytes(b[4]) for b in ordered(root, role) if b[1][1] <= limit]
    record.update(peakKiB=usage["producer"].ru_maxrss, relayPeakKiB=[first["relay"].ru_maxrss])
    if epoch_snapshots:
        from snapshot_pressure import extract
        require(read(path) == config, "changed ledger configuration")
        record["snapshotTrace"] = extract(root / "producer/events.jsonl", record, settings)
    if fault:
        require(digest(producer_binary) == build["controlBinary"], "changed negative control")
    else:
        record["relayPeakKiB"].append(usage["relay"].ru_maxrss)
    return record


def check_peer(record, epochs, *, stop=None):
    require(record["chain"] == record["received"] and len(record["chain"]) >= 1033,
            "different or incomplete relay chain")
    require(record["relayProbes"] == record["probes"], "different relay genesis")
    first = epochs[0]["blocks"]
    outage = record["outage"]
    if stop is not None:
        from itertools import accumulate
        require(outage["stopped"] >= stop, "outage before burst")
        first = next((n for n in accumulate(row["blocks"] for row in epochs)
                      if n > outage["stopped"]), 0)
    require(0 < outage["before"] <= outage["stopped"] < first <= outage["offline"]
            <= outage["opened"] and outage["offline"] < len(record["chain"])
            <= outage["after"] + 1, "relay did not miss and recover the boundary")
    require(record["link"]["targetRttMs"] == 90.84 and record["link"]["bytes"] > 0,
            "wrong loopback link")
    peaks = record["relayPeakKiB"]
    require(len(peaks) == 2 and all(type(n) is int and n > 0 for n in [*peaks, record["peakKiB"]]),
            "missing process peak")
    return dict(outage=outage, relayPeakKiB=peaks, linkBytes=record["link"]["bytes"])


def check_control(record, result):
    """A negative fixture must identify the exact first bad block and its valid parent."""
    bad = result["firstInvalid"]
    height = bad["height"]
    prefix = record["received"]
    require(record["control"] == result["control"] and len(record["controlBinary"]) == 64
            and record["controlBinary"] not in (record["binary"], NODE_SHA256),
            "wrong control executable")
    require(record["relayProbes"] == record["probes"] and len(record["chain"]) >= 1033
            and 0 < len(prefix) == height and prefix == record["chain"][:height],
            "wrong validated prefix")
    decoded = [decode_block(raw)[:2] for raw in prefix]
    body, parent = decoded[-1]
    require(record["relayTip"] == dict(block=height-1, slot=body[1], hash=bad["parent"])
            and parent.hex() == bad["parent"] and record["validated"]
            and set(record["validated"]) <= {key.hex() for _, key in decoded},
            "unexpected chain selection after rejection")
    reason = record["error"]
    supplied = bad["supplied"]
    require(record["invalidHash"] == bad["hash"] and "InvalidCommitment" in reason
            and bad["expected"] in reason and ("Nothing" in reason) == (supplied is None)
            and (supplied is None or supplied in reason), "wrong rejection")
    peaks = record["relayPeakKiB"]
    require(len(peaks) == 1 and all(type(p) is int and p > 0 for p in [*peaks, record["peakKiB"]])
            and record["link"]["targetRttMs"] == 90.84 and record["link"]["bytes"] > 0,
            "missing control observations")
    # The first rejected transaction-bearing block is in epoch two. All
    # earlier epoch-two blocks are empty by construction.
    return dict(controlBinary=record["controlBinary"], validatedBlocks=height,
                validatedTransactions=sum(r["transactions"] for r in result["perEpoch"][:2]),
                validatedScripts=sum(r["scripts"] for r in result["perEpoch"][:2]),
                relayTip=record["relayTip"], relayPeakKiB=peaks,
                rejectionReason="InvalidCommitment", linkBytes=record["link"]["bytes"])


def load_trial(folder, signed, suite, fault, outputs=MAINNET_OUTPUTS):
    raw = (folder / "network.cbor.gz").read_bytes()
    data = cbor2.loads(gzip.decompress(raw))
    require(fault == data.get("control") and (signed or not fault), "wrong trial mode")
    require(data["cli"] == CLI_SHA256, "unknown CLI")
    if signed:
        require(data["binary"] != NODE_SHA256 and len(data["plan"]) == 64, "missing v2 identity")
    else:
        require(data["binary"] == NODE_SHA256 and "plan" not in data, "unexpected upstream identity")
    if suite:
        tools = read(suite)["tools"]
        require(signed and data["cli"] == tools["cli"] and tools["build"]["candidate"] ==
                dict(binary=data["binary"], plan=data["plan"]), "different private suite")
    regenerate(data, outputs)
    return data, sha256(raw).hexdigest()


def report(folder, signed, suite=None, fault=None):
    data, archive = load_trial(folder, signed, suite, fault)
    result = audit_chain(data, signed=signed, heap=HEAP, lead=LEAD, fault=fault)
    peer = check_control(data, result) if fault else check_peer(data, result["perEpoch"])
    result.update(peer, archive=archive, plan=data.get("plan"))
    return result


def main(branch_trial=None, branch_audit=None, description=__doc__, pilot=None):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("output", type=Path)
    parser.add_argument("--run", type=Path, nargs=2, metavar=("NODE", "CLI"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--stock", action="store_true", help="use the ten-field upstream release")
    if not branch_trial:
        mode.add_argument("--fault", choices=("missing", "incorrect"),
                          help="require rejection of a signed epoch-two negative control")
    if pilot:
        parser.add_argument("--pilot", action="store_true", help="reproduce the reduced upstream fork")
    parser.add_argument("--suite", type=Path, help="require the candidate and CLI from this suite.json")
    args = parser.parse_args()
    signed = not args.stock
    profile = pilot if getattr(args, "pilot", False) else {}
    if profile and signed:
        parser.error("--pilot requires --stock")
    fault = getattr(args, "fault", None)
    if args.run:
        args.output.mkdir(parents=True)
        with TemporaryDirectory() as tmp:
            try:
                params = (*(p.resolve() for p in args.run), Path(tmp), signed)
                data = branch_trial(*params, **profile) if branch_trial else trial(*params, fault)
            except Exception:
                for path in (Path(tmp) / "network").glob("*/stderr"):
                    print(path.parent.name, path.read_text()[-1800:], flush=True)
                raise
        raw = gzip.compress(cbor2.dumps(data), mtime=0)
        (args.output / "network.cbor.gz").write_bytes(raw)
    if branch_audit:
        data, archive = load_trial(args.output, signed, args.suite, None,
                                   outputs=profile.get("outputs", MAINNET_OUTPUTS))
        summary = branch_audit(data, signed, **profile) | dict(archive=archive)
    else:
        summary = report(args.output, signed, args.suite, fault)
    target = args.output / "summary.json"
    if args.run:
        write(target, summary)
    require(read(target) == summary, "changed pair result")
    print(json.dumps(summary, indent=2))
    if args.run and signed and os.environ.get("GITHUB_ACTIONS") == "true":
        label = "partition" if branch_trial else (fault or "pair")
        print(f"::notice title=V2 full-size {label}::" + json.dumps(summary, separators=(",", ":")))


if __name__ == "__main__":
    main()
