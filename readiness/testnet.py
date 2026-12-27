"""Run a producer and two validating relays over delayed TCP connections."""

import argparse
from contextlib import ExitStack, closing
import csv
import gzip
import json
from pathlib import Path
import platform
import tempfile
import time

from workload import EPOCH, Submission, network, populate, transfers
from links import link
from cluster import (
    CONTROL,
    MAGIC,
    PAYMENT,
    generate,
    node,
    ports,
    query,
    read,
    wait_for,
    write,
)
from measure import blocks, combine, distribution, micros, resources, times, trie

PUSH = "UpdateLedgerDbTraceEvent.StartedPushingBlockToTheLedgerDb"
ROLES = ("producer", "relay", "edge")
TX_ONLY, STAKE_ONLY = 20261226, 20261227
MODES = {CONTROL: "off", TX_ONLY: "tx", STAKE_ONLY: "stake", MAGIC: "on"}


def header_fields(magic, slot, epoch, ids, stake):
    if magic not in MODES:
        raise ValueError("unknown private network")
    if magic == CONTROL:
        return []
    tx = bytes(32) if magic == STAKE_ONLY else trie(ids)
    pools = bytes(32) if magic == TX_ONLY else stake
    return [combine(magic, slot, epoch, tx, pools)]


def next_adoption(log):
    # Logs can end partway through a JSON object while a node is writing.
    while True:
        pos = log.tell()
        line = log.readline()
        if not line.endswith("\n"):
            log.seek(pos)
            return None
        if not line.startswith("{"):
            continue
        event = json.loads(line).get("data")
        if not isinstance(event, dict):
            continue
        if event.get("kind") in ("InvalidBlock", "TraceForgedInvalidBlock"):
            raise ValueError("invalid block on producer")
        if event.get("kind") == "TraceAdoptedBlock":
            return event


def drive(cli, logs, magic, batches):
    producer = logs["producer"]
    snapshots = {}
    with (
        producer.open() as stream,
        closing(Submission(producer.parent / "node.socket", magic)) as conn,
    ):
        for i, batch in enumerate(batches + [[], []]):
            adopted = wait_for(lambda: next_adoption(stream), 45, "producer stopped forging")
            epoch = adopted["slot"] // EPOCH
            if epoch not in snapshots:
                snapshots[epoch] = query(
                    cli, producer, magic, "stake-snapshot", "--all-stake-pools"
                )
                print("observed epoch", epoch, "at block", i, flush=True)
            for payment in batch:
                conn.submit(payment.tx)
        for role in ROLES[1:]:
            wait_for(
                lambda: (query(cli, logs[role], magic, "tip").get("slot") or 0) >= adopted["slot"],
                45,
                f"{role} did not catch up",
            )
    return snapshots, adopted["slot"]


def timings(log):
    return times(
        log,
        {
            "TraceForgingMempoolSnapshot": lambda e: e["slot"],
            "TraceForgedBlock": lambda e: e["block"],
            "TraceAdoptedBlock": lambda e: e["blockHash"],
            PUSH: lambda e: e["currentBlock"].split("@")[0],
            "ValidCandidate": lambda e: e["block"].split("@")[0],
            "InvalidBlock": lambda e: str(e["block"]),
        },
    )


def check(root, magic, weights, batches, snapshots, end, trial):
    logs = {r: timings(root / r / "events.jsonl") for r in ROLES}
    if any(t["InvalidBlock"] for t in logs.values()):
        raise ValueError("unexpected invalid block")
    active = {e: distribution(s) for e, s in snapshots.items()}
    actual = sorted((v["stakeSet"] for v in snapshots[0]["pools"].values()), reverse=True)
    if actual != weights:
        raise ValueError(f"unexpected genesis distribution, observed {len(actual)} pools")
    if len(batches) >= 1024 and (
        not {0, 1, 2} <= active.keys() or active[0] != active[1] or active[1] == active[2]
    ):
        raise ValueError("missing stake rotation")
    expected = [p.txid for batch in batches for p in batch]
    producer = logs["producer"]
    deposits = {batch[0].txid for batch in batches if batch}
    initial_payments = 0
    observed = []
    previous = None
    samples = []
    for key, body, raw, ids in sorted(blocks(root / "edge/db"), key=lambda b: b[1][0]):
        height, slot, parent = body[:3]
        if slot > end:
            break
        epoch = slot // EPOCH
        if height != len(samples) or parent != previous:
            raise ValueError(f"disconnected chain at slot {slot}")
        if body[10:] != header_fields(magic, slot, epoch, ids, active[epoch]):
            raise ValueError(f"wrong signed commitment at slot {slot}")
        if epoch == 0:
            initial_payments += sum(tx in deposits for tx in ids)
        observed.extend(ids)
        previous = bytes.fromhex(key)
        forged = producer["TraceForgedBlock"][key]
        row = dict(
            trial=trial,
            mode=MODES[magic],
            height=height,
            slot=slot,
            epoch=epoch,
            txs=len(ids),
            bodyBytes=body[6],
            headerBytes=len(raw),
            forgeUs=micros(forged, producer["TraceForgingMempoolSnapshot"][slot]),
            adoptionUs=micros(producer["TraceAdoptedBlock"][key], forged),
        )
        # ChainDB can accept a batch of candidates. A timestamp for the tip
        # cannot be attributed to individual blocks earlier in that batch.
        for role, t in logs.items():
            valid = t["ValidCandidate"].get(key)
            push = t[PUSH].get(key)
            row[role + "ValidationUs"] = micros(valid, push) if valid and push else None
            if role != "producer":
                row[role + "Us"] = micros(valid, forged) if valid else None
        samples.append(row)
    if not samples or samples[-1]["slot"] != end or observed != expected:
        raise ValueError(
            f"wrong tip or payment sequence, observed {len(observed)} of {len(expected)}"
        )
    if 2 in snapshots:
        change = snapshots[2]["total"]["stakeSet"] - snapshots[0]["total"]["stakeSet"]
        if change != initial_payments * PAYMENT:
            raise ValueError("stake change does not match included payments")
    return samples


def trial(binary, cli, seed, byron, root, weights, batches, magic, index, trace=False, *, placement=None):
    placement = placement or {}
    start = network(seed, byron, root, magic)
    print("trial", index, magic, flush=True)
    usage = {}
    addresses = ports(3)
    with ExitStack() as stack:

        def launch(i, peers):
            return stack.enter_context(
                node(
                    binary,
                    seed,
                    root,
                    ROLES[i],
                    addresses[i],
                    peers,
                    1 if i == 0 else None,
                    heap_mib=512,
                    usage=usage,
                    ipc=trace,
                    eventlog=trace,
                    cpus=placement.get(ROLES[i]),
                )
            )

        producer = launch(0, [])
        near, near_stats = stack.enter_context(link(addresses[0], 90.84, 0.17, cpus=placement.get("near")))
        relay = launch(1, [near])
        far, far_stats = stack.enter_context(link(addresses[0], 209.39, 2.53, cpus=placement.get("far")))
        edge = launch(2, [far])
        logs = dict(producer=producer, relay=relay, edge=edge)
        # The first node opens its socket only after genesis.
        if time.time() >= start + 10:
            raise TimeoutError("slow startup or interrupted host clock")
        snapshots, end = drive(cli, logs, magic, batches)
    write(root / "snapshots.json", snapshots)
    samples = check(root, magic, weights, batches, snapshots, end, index)
    mode = samples[0]["mode"]
    resources_by_role = list(resources(root, index, mode))
    for r in resources_by_role:
        db = root / r["role"] / "db"
        r["dbEntries"] = " ".join(sorted(p.name for p in db.iterdir()))
        r["dbBytes"] = sum(p.stat().st_size for p in db.rglob("*") if p.is_file())
        r["peakRss"] = usage[r["role"]].ru_maxrss * (1 if platform.system() == "Darwin" else 1024)
    for role, stats in [("relay", near_stats), ("edge", far_stats)]:
        if not stats["bytes"]:
            raise ValueError("unused link")
        stats.pop("firstReadNs")
        print(role, stats, flush=True)
    if trace:
        from phases import summarize

        for resource in resources_by_role:
            role = resource["role"]
            spans, stats = summarize(root / role / "node.eventlog", samples, role)
            resource.update(stats)
            write(root / role / "phases.json", spans)
    return dict(
        samples=samples,
        resources=resources_by_role,
        links=dict(relay=near_stats, edge=far_stats),
    )


def run(
    binary, cli, fixture, output, work, count, rounds, isolate=False, trace=False, observe=None
):
    work.mkdir(mode=0o700)
    output.mkdir(parents=True, exist_ok=False)
    seed = work / "seed"
    control = work / "control"
    generate(cli, seed)
    generate(cli, control, magic=CONTROL)
    seeds = {CONTROL: control, MAGIC: seed}
    if isolate:
        for magic in (TX_ONLY, STAKE_ONLY):
            seeds[magic] = work / MODES[magic]
            generate(cli, seeds[magic], magic=magic)
    weights = read(fixture / "weights.json")
    details = populate(seed, weights)
    batches = transfers(cli, seed, details, fixture / "traffic.csv", count)
    if len(batches) != count:
        raise ValueError("insufficient demand rows")
    order = list(MODES) if isolate else [CONTROL, MAGIC]
    for i in range(rounds):
        for magic in order if i % 2 == 0 else reversed(order):
            root = work / f"{i}-{magic}"
            if observe:
                observe(i, MODES[magic], "before")
            result = trial(
                binary,
                cli,
                seed,
                seeds[magic],
                root,
                weights,
                batches,
                magic,
                i,
                trace,
            )
            mode = result["samples"][0]["mode"]
            if observe:
                observe(i, mode, "after")
            for label in ("samples", "resources"):
                data = result[label]
                with (output / f"{i}-{mode}-{label}.csv").open("w") as f:
                    writer = csv.DictWriter(f, fieldnames=data[0], lineterminator="\n")
                    writer.writeheader()
                    writer.writerows(data)
            write(output / f"{i}-{mode}-links.json", result["links"])
            if trace:
                phases = {r: read(root / r / "phases.json") for r in ROLES}
                encoded = json.dumps(phases, separators=(",", ":")).encode()
                (output / f"{i}-{mode}-phases.json.gz").write_bytes(gzip.compress(encoded, mtime=0))
            print("checked", len(result["samples"]), "blocks", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("binary", "cli", "fixture", "output"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--work", type=Path)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--blocks", type=int, default=1024)
    parser.add_argument(
        "--isolate", action="store_true", help="include tx-only and stake-only networks"
    )
    parser.add_argument(
        "--trace", action="store_true", help="record commitment events from a trace build"
    )
    args = parser.parse_args()
    if args.rounds < 1 or args.blocks < 1:
        parser.error("expected positive blocks and rounds")
    with tempfile.TemporaryDirectory() as tmp:
        run(
            args.binary.resolve(),
            args.cli.resolve(),
            args.fixture,
            args.output,
            (args.work or Path(tmp) / "network").resolve(),
            args.blocks,
            args.rounds,
            args.isolate,
            args.trace,
        )
