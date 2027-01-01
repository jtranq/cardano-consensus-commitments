"""Exercise the v2 producer and two relays with script traffic and a relay restart."""

import argparse
from contextlib import ExitStack, closing
import csv
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time

import cbor2

from candidate_network import MAINNET_OUTPUTS, probes, reject_wrong_answer, sample_outputs, seed_outputs
from check_independent import pools, tx_cases
from cluster import PAYMENT, generate, node, ports, query, read, wait_for
from election import Distribution, combine, consensus
from election_trial import MAGIC, decode_block, ordered, require
import independent_v2 as other
from integrated import DATA
from links import link
from linux_trial import digest
from pair_input import trie
from script_workload import TRAFFIC, scripted
from testnet import ROLES, next_adoption, timings
from workload import Submission, network, populate


def entries(rows, field, registrations):
    require(rows["pools"].keys() == registrations.keys(), "incomplete registration map")
    return {bytes.fromhex(p): (v[field], bytes.fromhex(registrations[p]["vrf"]))
            for p, v in rows["pools"].items()}


def distribution(rows, field, registrations):
    table = entries(rows, field, registrations)
    tree = other.Tree(table)
    ref = Distribution((p, n, vrf) for p, (n, vrf) in table.items())
    require(tree.root == ref.root and tree.total == rows["total"][field], "stake disagreement")
    return tree.root


def linked_roots(snapshots, registrations):
    require(sorted(snapshots) == list(range(len(snapshots))) and len(snapshots) >= 3,
            "expected consecutive snapshots from epoch zero")
    roots = []
    for e in range(len(snapshots)):
        pair = [distribution(snapshots[e], f, registrations) for f in ("stakeSet", "stakeMark")]
        if e:
            require(roots[-1] == pair[0], "forecast did not promote")
        else:
            roots.append(pair[0])
        roots.append(pair[1])
    require(roots[0] == roots[1] and roots[1] != roots[2], "missing active stake change")
    return roots


def check(record):
    stakes = record["snapshots"]
    registrations = record["registrations"]
    weights = read(DATA / "weights.json")
    require(sorted((v["stakeSet"] for v in stakes[0]["pools"].values()), reverse=True) == weights,
            "wrong initial stake weights")
    markers = dict.fromkeys(probes(record["outputs"], weights), 2_000_000)
    require(record["probes"] == dict.fromkeys(ROLES, markers), "genesis probe mismatch")
    roots = linked_roots(stakes, registrations)
    for peer in ROLES[1:]:
        for field in ("stakeSet", "stakeMark"):
            require(distribution(record["relays"][peer], field, registrations) ==
                    distribution(stakes[len(stakes)-1], field, registrations),
                    "relay and producer finished with different election state")

    batches = record["batches"]
    with TRAFFIC.open() as stream:
        demand = [int(r["transactions"]) for r in csv.DictReader(stream)][:len(batches)]
    require(list(map(len, batches)) == demand and record["traffic"] == digest(TRAFFIC),
            "wrong workload")
    expected = [tx for batch in batches for tx in batch]
    deposits = {batch[0] for batch in batches if batch}
    observed, counts = [], [0] * len(stakes)
    initial = 0
    script_counts = [0] * len(stakes)
    tx_counts = [0] * len(stakes)
    openings = dict(pool=0, rejectedPool=0, transaction=0, rejectedTransaction=0)
    transcript = sha256()
    previous, last = None, -1
    for i, raw in enumerate(record["chain"]):
        header, key, ids = decode_block(raw)
        height, slot, parent = header[:3]
        require(height == i and slot > last and parent == previous, "disconnected block")
        previous, last = key, slot
        epoch = slot // record["length"]
        require(epoch < len(stakes), "missing snapshot")
        counts[epoch] += 1
        a, b = roots[epoch:epoch+2]
        state = consensus(epoch, a, b)
        tx = trie(ids)
        native = combine(MAGIC, slot, epoch, tx, state)
        independent = other.commitment(MAGIC, slot, epoch, other.transactions(ids)[0],
                                       other.elections(epoch, a, b))
        require(header[10] == native == independent, f"incorrect signed field at {slot}")
        context = MAGIC, slot, epoch, header[10]
        if counts[epoch] == 1:
            rows = [entries(stakes[epoch], f, registrations) for f in ("stakeSet", "stakeMark")]
            result = pools(rows, context, tx)
            transcript.update(bytes.fromhex(result["transcript"]))
            openings["pool"] += result["valid"]
            openings["rejectedPool"] += result["rejected"]
        if ids:
            result = tx_cases(ids, context=context, state=state)
            openings["transaction"] += result["valid"]
            openings["rejectedTransaction"] += result["rejected"]
        _, _, witnesses, _, invalid = cbor2.loads(raw)[1]
        require(not invalid and len(witnesses) == len(ids), "invalid script or missing witness")
        script_counts[epoch] += sum(5 in w for w in witnesses)
        tx_counts[epoch] += len(ids)
        if epoch == 0:
            initial += sum(tx in deposits for tx in ids)
        observed.extend(ids)
    require(all(counts) and observed == expected and len(set(observed)) == len(observed),
            "missing epoch or transaction order changed")
    scripts = sum(script_counts)
    require(scripts == (len(expected) + 2) // 4 and all(script_counts[:3])
            and record["rejection"] == "PlutusV2 evaluation failed", "script controls")
    change = stakes[2]["total"]["stakeSet"] - stakes[0]["total"]["stakeSet"]
    require(change == initial * PAYMENT > 0, "stake movement did not match deposits")
    outage = record["outage"]
    # The producing node's height after shutdown and immediately before
    # relaunch must bracket a signed boundary on this very chain.
    require(0 <= outage["before"] <= outage["stopped"] < counts[0] <= outage["offline"]
            < len(record["chain"]) <= outage["after"] + 1, "no relay catch-up across epoch")
    for role, delay in zip(ROLES[1:], (90.84, 209.39), strict=True):
        link_stats = record["links"][role]
        require(link_stats["bytes"] > 0 and link_stats["targetRttMs"] == delay,
                "inactive or misconfigured link")
    return dict(blocksByEpoch=counts, scriptsByEpoch=script_counts, transactionsByEpoch=tx_counts,
                pools=len(weights), transactions=len(observed),
                proofs=openings, poolTranscript=transcript.hexdigest(),
                scripts=scripts, roots=[x.hex() for x in roots], outputs=record["outputs"],
                links={k: v["bytes"] for k, v in record["links"].items()}, outage=outage,
                tip=previous.hex(), candidate=record["candidate"], cli=record["cli"],
                genesisHash=record["genesisHash"], slotMs=record["slotMs"],
                epochLength=record["length"], demandRows=len(batches))


def trial(build, cli, work, *, outputs, batches, k, slot_ms, heap, lead):
    binary = build / "honest"
    def identity():
        return dict(binary=digest(binary), plan=digest(build / "honest.plan.json"))

    before = identity()
    weights = read(DATA / "weights.json")
    seed, root = work / "seed", work / "nodes"
    generate(cli, seed, magic=MAGIC)
    details = populate(seed, weights)
    network(seed, seed, root, MAGIC, k=k, slot=slot_ms / 1000, start=int(time.time()) + lead)
    registrations = read(root / "shelley-genesis.json")["extraConfig"]["stakePools"]["data"]
    genesis = seed_outputs(root, outputs, stream=outputs == MAINNET_OUTPUTS)
    addresses = dict(zip(ROLES, ports(3), strict=True))
    record = dict(candidate=before, cli=digest(cli), registrations=registrations,
                  outputs=outputs, length=k*20, slotMs=slot_ms, genesisHash=genesis,
                  traffic=digest(TRAFFIC), snapshots={}, outage={}, relays={}, probes={})

    def launch(role, peers, pool=None):
        return node(binary, seed, root, role, addresses[role], peers, pool, ipc=True,
                    heap_mib=heap, startup_timeout=1800, shutdown_timeout=300)

    def snapshot(log):
        return query(cli, log, MAGIC, "stake-snapshot", "--all-stake-pools")

    def height(log):
        tip = query(cli, log, MAGIC, "tip")
        return tip.get("block")

    def caught(log, slot):
        tip = query(cli, log, MAGIC, "tip")
        return tip if (tip.get("slot") or 0) >= slot else None

    with ExitStack() as stack:
        near, a = stack.enter_context(link(addresses["producer"], 90.84, 0.17))
        far, b = stack.enter_context(link(addresses["producer"], 209.39, 2.53))
        relay = stack.enter_context(launch("relay", [near]))
        endpoint = stack.enter_context(ExitStack())
        edge = endpoint.enter_context(launch("edge", [far]))
        producer = stack.enter_context(launch("producer", [], 1))
        for role, log in zip(ROLES, (producer, relay, edge), strict=True):
            record["probes"][role] = sample_outputs(cli, log, outputs, weights, magic=MAGIC)
        model = query(cli, producer, MAGIC, "protocol-parameters")["costModels"]["PlutusV2"]
        schedule, bad = scripted(seed, details, model, batches)
        record["batches"] = [[p.txid for p in batch] for batch in schedule]
        with producer.open() as stream, closing(
                Submission(producer.parent / "node.socket", MAGIC, timeout=120)) as conn:
            sent = 0
            for cursor in range(batches + 2048):
                adopted = wait_for(lambda: next_adoption(stream), lead + 120 if not cursor else 120,
                                   "producer stopped")
                end = adopted["slot"]
                epoch = end // record["length"]
                if epoch not in record["snapshots"]:
                    record["snapshots"][epoch] = snapshot(producer)
                if cursor == batches // 8:
                    record["outage"]["before"] = wait_for(lambda: height(edge), 90, "edge tip")
                    endpoint.close()
                    record["outage"]["stopped"] = height(producer)
                if epoch >= 1 and "stopped" in record["outage"] and "offline" not in record["outage"]:
                    record["outage"]["offline"] = height(producer)
                    edge = endpoint.enter_context(launch("edge", [far]))
                if cursor < batches:
                    for tx in schedule[cursor]:
                        if sent == 1:
                            record["rejection"] = reject_wrong_answer(conn, bad)
                        conn.submit(tx.tx)
                        sent += 1
                if cursor >= batches + 8 and epoch >= 2:
                    break
            else:
                raise TimeoutError("missing second boundary")
        for name, log in (("relay", relay), ("edge", edge)):
            wait_for(lambda: caught(log, end), 600, "relay did not recover")
            record["relays"][name] = snapshot(log)
        record["outage"]["after"] = height(edge)
        record["links"] = dict(relay=a, edge=b)

    require(identity() == before and digest(cli) == record["cli"], "build changed during trial")
    for role in ROLES:
        require(not timings(root / role / "events.jsonl")["InvalidBlock"], "unexpected rejection")
        chain = [bytes(r[4]) for r in ordered(root, role) if r[1][1] <= end]
        if role == "producer":
            record["chain"] = chain
        require(chain and chain == record["chain"], "different relay history")
    require(decode_block(record["chain"][-1])[0][1] == end, "missing final block")
    return record


def recheck(output):
    raw = (output / "network.cbor.gz").read_bytes()
    report = check(cbor2.loads(gzip.decompress(raw)))
    report["archive"] = sha256(raw).hexdigest()
    require(report == json.loads((output / "summary.json").read_bytes()), "changed run")
    return report


def exercise(build, cli, output, *, scale=False):
    output.mkdir(parents=True)
    parameters = (dict(outputs=MAINNET_OUTPUTS, batches=1024, k=700, slot_ms=100,
                       heap=16384, lead=1200) if scale else
                  dict(outputs=50000, batches=224, k=160, slot_ms=10, heap=768, lead=10))
    with TemporaryDirectory() as tmp:
        try:
            record = trial(build, cli, Path(tmp), **parameters)
        except Exception:
            for path in (Path(tmp) / "nodes").glob("*/stderr"):
                with path.open("rb") as stream:
                    stream.seek(max(0, stream.seek(0, 2) - 800))
                    print(path.parent.name, stream.read().decode(errors="replace"), flush=True)
            raise
    raw = gzip.compress(cbor2.dumps(record), mtime=0)
    (output / "network.cbor.gz").write_bytes(raw)
    summary = check(cbor2.loads(gzip.decompress(raw)))
    summary["archive"] = sha256(raw).hexdigest()
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print("Three-node v2 workload", summary, flush=True)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print("::notice title=V2 relay workload::" + json.dumps(summary, separators=(",", ":")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--run", type=Path, nargs=2, metavar=("BUILD", "CLI"))
    parser.add_argument("--scale", action="store_true")
    args = parser.parse_args()
    if args.run:
        exercise(*(p.resolve() for p in args.run), args.output.resolve(), scale=args.scale)
    else:
        if args.scale:
            parser.error("--scale requires --run")
        print(recheck(args.output))
