"""Run a full-size private producer and restarting validating peer on one Linux host."""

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
from election_trial import MAGIC, ordered, require
from integrated import DATA
from links import link
from linux_trial import digest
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


def trial(binary, cli, work, signed):
    build = identity(binary, cli, signed)
    weights = read(DATA / "weights.json")
    seed, root = work / "seed", work / "network"
    generate(cli, seed, magic=MAGIC)
    details = populate(seed, weights)
    network(seed, seed, root, MAGIC, k=K, slot=SLOT_MS / 1000, start=int(time.time()) + LEAD)
    template = read(root / "shelley-genesis.json")
    genesis = seed_outputs(root, MAINNET_OUTPUTS, stream=True)
    inputs = root / "funds.json"
    record = dict(**build, cli=digest(cli), traffic=digest(TRAFFIC), genesis=genesis,
                  template=template, snapshots={}, fundsBytes=inputs.stat().st_size,
                  fundsSha256=digest(inputs))
    p, r = ports(2)
    usage, first, outage = {}, {}, {}

    def launch(name, port, peers, stats, pool=None):
        return node(binary, seed, root, name, port, peers, pool, ipc=True, usage=stats,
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
        record["probes"] = sample_outputs(cli, producer, MAINNET_OUTPUTS, weights, magic=MAGIC)
        record["relayProbes"] = sample_outputs(cli, relay_log, MAINNET_OUTPUTS, weights, magic=MAGIC)
        record["startupToProbesNs"] = time.monotonic_ns() - began
        print("Verified dormant outputs on both nodes", flush=True)
        resumed = None

        def observe(i, epoch):
            nonlocal resumed
            if i == STOP:
                outage["before"] = wait_for(lambda: tip(relay_log).get("block"), 90, "relay tip")
                peer.close()
                outage["stopped"] = tip(producer)["block"]
                print("Relay down", outage, flush=True)
            if epoch >= 1 and resumed is None and "stopped" in outage:
                outage["offline"] = tip(producer)["block"]
                resumed = worker.submit(peer.enter_context, launch("relay", r, [proxy], usage))
                print("Restart requested", outage, flush=True)
            if resumed is not None and resumed.done() and "opened" not in outage:
                resumed.result()
                outage["opened"] = tip(producer)["block"]
                print("Relay socket reopened", outage, flush=True)

        end = drive(cli, seed, details, producer, record, LEAD, observe)
        require(resumed is not None, "no relay restart")
        resumed.result()
        outage.setdefault("opened", tip(producer)["block"])

        def caught():
            t = tip(relay_log)
            return t if (t.get("slot") or 0) >= end else None

        final = wait_for(caught, 900, "relay did not catch up", interval=0.5)
        outage["after"] = final["block"]
        record.update(outage=outage, link=stats)
        print("Caught up", end, outage, flush=True)

    require(build == identity(binary, cli, signed), "changed build")
    for role, key in (("producer", "chain"), ("relay", "received")):
        require(not timings(root / role / "events.jsonl")["InvalidBlock"], "unexpected rejection")
        record[key] = [bytes(b[4]) for b in ordered(root, role) if b[1][1] <= end]
    record.update(peakKiB=usage["producer"].ru_maxrss,
                  relayPeakKiB=[first["relay"].ru_maxrss, usage["relay"].ru_maxrss])
    return record


def check_peer(record, epochs):
    require(record["chain"] == record["received"] and len(record["chain"]) >= 1033,
            "different or incomplete relay chain")
    require(record["relayProbes"] == record["probes"], "different relay genesis")
    first = epochs[0]["blocks"]
    outage = record["outage"]
    require(0 < outage["before"] <= outage["stopped"] < first <= outage["offline"]
            <= outage["opened"] and outage["offline"] < len(record["chain"])
            <= outage["after"] + 1, "relay did not miss and recover the boundary")
    require(record["link"]["targetRttMs"] == 90.84 and record["link"]["bytes"] > 0,
            "wrong loopback link")
    peaks = record["relayPeakKiB"]
    require(len(peaks) == 2 and all(type(n) is int and n > 0 for n in [*peaks, record["peakKiB"]]),
            "missing process peak")
    return dict(outage=outage, relayPeakKiB=peaks, linkBytes=record["link"]["bytes"])


def report(folder, signed, suite=None):
    raw = (folder / "network.cbor.gz").read_bytes()
    data = cbor2.loads(gzip.decompress(raw))
    require(data["cli"] == CLI_SHA256, "unknown CLI")
    if signed:
        require(data["binary"] != NODE_SHA256 and len(data["plan"]) == 64, "missing v2 identity")
    else:
        require(data["binary"] == NODE_SHA256 and "plan" not in data, "unexpected upstream identity")
    if suite:
        tools = read(suite)["tools"]
        require(signed and data["cli"] == tools["cli"] and tools["build"]["candidate"] ==
                dict(binary=data["binary"], plan=data["plan"]), "different private suite")
    regenerate(data)
    result = audit_chain(data, signed=signed, heap=HEAP, lead=LEAD)
    result.update(check_peer(data, result["perEpoch"]), archive=sha256(raw).hexdigest(),
                  plan=data.get("plan"))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--run", type=Path, nargs=2, metavar=("NODE", "CLI"))
    parser.add_argument("--stock", action="store_true", help="use the ten-field upstream release")
    parser.add_argument("--suite", type=Path, help="require the candidate and CLI from this suite.json")
    args = parser.parse_args()
    signed = not args.stock
    if args.run:
        args.output.mkdir(parents=True)
        with TemporaryDirectory() as tmp:
            try:
                data = trial(*(p.resolve() for p in args.run), Path(tmp), signed)
            except Exception:
                for path in (Path(tmp) / "network").glob("*/stderr"):
                    print(path.parent.name, path.read_text()[-1800:], flush=True)
                raise
        raw = gzip.compress(cbor2.dumps(data), mtime=0)
        (args.output / "network.cbor.gz").write_bytes(raw)
    summary = report(args.output, signed, args.suite)
    target = args.output / "summary.json"
    if args.run:
        write(target, summary)
    require(read(target) == summary, "changed pair result")
    print(json.dumps(summary, indent=2))
    if args.run and signed and os.environ.get("GITHUB_ACTIONS") == "true":
        print("::notice title=V2 full-size pair::" + json.dumps(summary, separators=(",", ":")))


if __name__ == "__main__":
    main()
