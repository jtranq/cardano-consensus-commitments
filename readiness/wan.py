"""Run one site of a three-site signed-header experiment on private TCP links."""

import argparse
from contextlib import closing, ExitStack
from datetime import datetime, timezone
from pathlib import Path
import platform
import shutil
import time

import cbor2
from bech32 import bech32_encode, convertbits

from testnet import timings, PUSH
from wan_clock import probe, server
from audit_network import inventory
from workload import network, populate, transfers, Submission
from cluster import CONTROL, MAGIC, events, generate, node, ports, query, read, wait_for, write
from links import link
from measure import blocks, combine, distribution, micros, resources, trie

SITES = "abc"
PORT = 24100


def prepare(cli, fixture, folder, extended=False):
    folder.mkdir(mode=0o700)
    seed = folder / "seed"
    generate(cli, seed, pools=3)
    generate(cli, folder / "control", magic=CONTROL)
    details = populate(seed, read(fixture / "weights.json"))
    count = 2048 if extended else 1024
    batches = transfers(cli, seed, details, fixture / "traffic.csv", count)
    if len(batches) != count:
        raise ValueError("unexpected demand record count")
    (folder / "payments.cbor").write_bytes(cbor2.dumps([[p.tx for p in b] for b in batches]))
    write(folder / "ids.json", [[p.txid.hex() for p in b] for b in batches])


def pause_until(when):
    time.sleep(max(0, when - time.time()))


def submit_batches(cli, start, duration, batches, ids, log, magic):
    txs = [tx for batch in batches for tx in batch]
    expected = [key for batch in ids for key in batch]
    if len(txs) != len(expected) or len(set(expected)) != len(txs):
        raise ValueError("inconsistent payment trace")
    (initial,) = cbor2.loads(txs[0])[0][0]
    positions = {key: i for i, key in enumerate([initial[0].hex(), *expected])}
    change = cbor2.loads(txs[0])[0][1][0][0]
    address = bech32_encode("addr_test", convertbits(change, 8, 5, True))

    def confirmed():
        utxo = query(cli, log, magic, "utxo", "--address", address, "--output-json")
        (key,) = utxo
        txid, ordinal = key.split("#")
        if ordinal != "0":
            raise ValueError("unexpected change index")
        return positions[txid]

    retries = 0
    with closing(Submission(log.parent / "node.socket", magic)) as conn:

        def offer(tx):
            try:
                conn.submit(tx)
            except ValueError as error:
                if "All inputs are spent" not in str(error):
                    raise
                return False
            return True

        def restore(stop):
            nonlocal retries
            # The producer may switch to a fork without a payment that a
            # later transaction spends. Its change address has one UTxO.
            # Reoffer the exact signed suffix, including any mempool overlap.
            retries += 1
            cursor = confirmed()
            for tx in txs[cursor:stop]:
                offer(tx)

        sent = 0
        for index, batch in enumerate(batches):
            pause_until(start + 6 + duration * 0.82 * index / len(batches))
            for tx in batch:
                if not offer(tx):
                    restore(sent)
                    if not offer(tx):
                        break
                sent += 1
            else:
                continue
            # Finish the scheduled batch even if a second switch raced the first.
            sent = sum(map(len, batches[: index + 1]))
            restore(sent)
        while time.time() < start + duration - 3:
            time.sleep(1)
            if confirmed() == len(txs):
                return len(txs), retries
            restore(len(txs))
        raise TimeoutError("the complete payment sequence was not adopted")


def tip(cli, log, magic):
    return query(cli, log, magic, "tip")


def snapshot(cli, log, magic):
    return query(cli, log, magic, "stake-snapshot", "--all-stake-pools")


def at_us(when):
    return round(when.timestamp() * 1e6)


def sampled(log):
    traces = timings(log)
    if traces["InvalidBlock"]:
        raise ValueError("unexpected invalid block")
    forged = {key: at_us(t) for key, t in traces["TraceForgedBlock"].items()}
    valid = {key: at_us(t) for key, t in traces["ValidCandidate"].items()}
    push = {key: at_us(t) for key, t in traces[PUSH].items()}
    tracked = [
        e["data"]
        for e in events(log)
        if e["data"].get("kind")
        in {"TraceNodeIsLeader", "TraceForgedBlock", "TraceAddBlockEvent.SwitchedToAFork"}
    ]
    return dict(
        forged=forged,
        slots={e["block"]: e["slot"] for e in tracked if e["kind"] == "TraceForgedBlock"},
        leaders=sum(e["kind"] == "TraceNodeIsLeader" for e in tracked),
        snapshots={slot: at_us(t) for slot, t in traces["TraceForgingMempoolSnapshot"].items()},
        valid=valid,
        push=push,
        switches=sum(e["kind"] == "TraceAddBlockEvent.SwitchedToAFork" for e in tracked),
    )


def canonical(db, anchor):
    """Follow the adopted tip. A volatile file can also contain losing forks."""
    records = {key: (body, raw, ids) for key, body, raw, ids in blocks(db)}
    key = anchor["hash"]
    result = []
    for height in range(anchor["block"], -1, -1):
        body, raw, ids = records[key]
        if body[0] != height or (result and body[1] >= result[-1][1][1]):
            raise ValueError("disconnected adopted chain")
        result.append((key, body, raw, ids))
        key = body[2].hex() if body[2] is not None else None
    if key is not None or result[0][1][1] != anchor["slot"]:
        raise ValueError("wrong chain endpoint")
    return list(reversed(result))


def audit(db, anchor, magic, epoch_slots, snapshots):
    stake = {int(e): distribution(s) for e, s in snapshots.items()}
    result = []
    for key, body, raw, ids in canonical(db, anchor):
        height, slot = body[:2]
        epoch = slot // epoch_slots
        root = combine(magic, slot, epoch, trie(ids), stake[epoch])
        if body[10:] != ([root] if magic == MAGIC else []):
            raise ValueError(f"incorrect signed root at {slot}")
        result.append(
            dict(
                hash=key,
                height=height,
                slot=slot,
                epoch=epoch,
                txids=[i.hex() for i in ids],
                header=raw.hex(),
                headerBytes=len(raw),
                bodyBytes=body[6],
                root=root.hex() if magic == MAGIC else "",
            )
        )
    return result


def stats(root, name, usage):
    (row,) = resources(root, 0, "", (name,))
    row.pop("trial")
    row.pop("mode")
    use = usage[name]
    row.update(
        peakRss=use.ru_maxrss * (1 if platform.system() == "Darwin" else 1024),
        inBlocks=use.ru_inblock,
        outBlocks=use.ru_oublock,
        majorFaults=use.ru_majflt,
    )
    db = root / name / "db"
    epoch_slots = read(root / "shelley-genesis.json")["epochLength"]
    row["storage"] = inventory(db, epoch_slots)
    row["dbBytes"] = sum(row["storage"]["bytes"].values())
    row["dbGroups"] = sorted(f.name for f in db.iterdir())
    return row


def fetch_peer(binary, cli, root, magic, name, target, expected, stake, usage, timeout, cpus=None):
    with link(target, 0.01, 0, 100, cpus=(cpus or {}).get("proxy")) as (peer, counters):
        with node(
            binary, None, root, name, ports(1)[0], [peer], ipc=True, heap_mib=2048, usage=usage, cpus=(cpus or {}).get("peer")
        ) as log:
            wait_for(lambda: tip(cli, log, magic).get("hash") == expected["hash"], timeout, name)
            if distribution(snapshot(cli, log, magic)).hex() != stake:
                raise ValueError("observer stake differs")
    trace = timings(log)
    if trace["InvalidBlock"]:
        raise ValueError("observer reported an invalid block")
    first = datetime.fromtimestamp(counters["firstReadNs"] / 1e9, timezone.utc)
    elapsed = micros(trace["ValidCandidate"][expected["hash"]], first)
    return dict(
        role=name,
        elapsedUs=elapsed,
        bytes=counters["bytes"],
        tip=expected["hash"],
        stake=stake,
        resource=stats(root, name, usage),
    )


def trial(binary, cli, fixture, root, site, mode, start, quick=False, extended=False, cpus=None):
    index = SITES.index(site)
    seed = fixture / "seed"
    magic = MAGIC if mode == "on" else CONTROL
    k, length, seconds, count = (32, 0.05, 85, 48) if quick else (200, 0.075, 1125, 1024)
    if extended:
        k, length, seconds, count = 200, 0.075, 2250, 2048
        if quick:
            seconds, count = 100, 48
    placement = {}
    if cpus:
        from sync_affinity import observation, pin

        plan = pin(cpus)
        placement = plan["roles"]
        before = observation()
    epoch_slots = 20 * k
    network(
        seed,
        seed if magic == MAGIC else fixture / "control",
        root,
        magic,
        k=k,
        slot=length,
        start=start,
    )
    if time.time() >= start:
        raise TimeoutError("worker started too late")
    usage, links, snapshots = {}, {}, {}
    producer_port, observer_port = ports(2)
    relay_port = PORT + index
    end = start + seconds
    # Relays dial the other two regions via site-local TCP forwarders.
    output = dict(
        mode=mode,
        site=site,
        start=start,
        duration=seconds,
        epochSlots=epoch_slots,
        count=count,
        submitted=0,
        sync=[],
    )
    with ExitStack() as stack:
        stack.enter_context(server(index))
        pause_until(start - 17)

        def clocks():
            return {peer: probe(j) for j, peer in enumerate(SITES) if j != index}

        output["before"] = clocks()
        if time.time() > start - 1:
            raise TimeoutError("clock measurements missed the start")
        pause_until(start - 8)
        upstream = [producer_port]
        for j, remote in enumerate(SITES):
            if remote != site:
                port, links[remote] = stack.enter_context(link(PORT + j, 0.01, 0, 100, cpus=placement.get("proxy")))
                upstream.append(port)
        # Start the producer listener first. The node waits for systemStart
        # before the local client socket is ready.
        producer = stack.enter_context(ExitStack())
        log = producer.enter_context(
            node(
                binary,
                seed,
                root,
                "producer",
                producer_port,
                [relay_port],
                index + 1,
                cpus=placement.get("off"),
                ipc=True,
                heap_mib=2048,
                usage=usage,
            )
        )
        relay = stack.enter_context(
            node(
                binary,
                None,
                root,
                "relay",
                relay_port,
                upstream,
                cpus=placement.get("on"),
                ipc=True,
                heap_mib=2048,
                usage=usage,
            )
        )
        print("live", site, time.time() - start, flush=True)
        if site == "a":
            batches = cbor2.loads((fixture / "payments.cbor").read_bytes())[:count]
            ids = read(fixture / "ids.json")[:count]
            output["submitted"], output["reoffers"] = submit_batches(
                cli, start, seconds, batches, ids, log, magic
            )
        if site == "b":
            # Keep a partially synchronized database across a long outage.
            with node(
                binary,
                None,
                root,
                "observer",
                observer_port,
                [PORT],
                cpus=placement.get("peer"),
                ipc=True,
                heap_mib=2048,
                usage=usage,
            ) as observer:
                pause_until(start + seconds * 0.38)
                output["interrupted"] = tip(cli, observer, magic)
        if site == "c":
            for epoch in range(int(seconds / (epoch_slots * length)) + 1):
                when = start + (epoch + 0.4) * epoch_slots * length
                pause_until(min(when, end - 6))
                current = tip(cli, relay, magic)
                if current.get("epoch") != epoch:
                    raise ValueError(f"expected epoch {epoch}, found {current.get('epoch')}")
                snapshots[epoch] = snapshot(cli, relay, magic)
                write(root / "snapshots.json", snapshots)
                print("epoch", epoch, current["block"], flush=True)
        pause_until(end)
        producer.close()
        output["after"] = clocks()
        pause_until(end + 12)
        anchor = tip(cli, relay, magic)
        final = distribution(snapshot(cli, relay, magic)).hex()
        output.update(tip=anchor, stake=final)
        print("frozen", anchor["block"], anchor["hash"], flush=True)
        write(root / "frozen.json", output)
        if site == "b":
            if not output["interrupted"].get("hash"):
                raise ValueError("observer did not follow the live chain")
            shutil.copytree(root / "observer/db", root / "resumed/db")
            for name in ("resumed", "cold0", "cold1"):
                item = fetch_peer(binary, cli, root, magic, name, PORT, anchor, final, usage, 70, placement)
                output["sync"].append(item)
                print(name, item["elapsedUs"], flush=True)
                write(root / "sync.json", output["sync"])
        else:
            pause_until(end + (55 if quick else 135))
    if cpus:
        from linux_trial import digest
        output.update(placement=plan, beforeHost=before, afterHost=observation(),
                      nodeSha256=digest(binary), cliSha256=digest(cli))
    output["links"] = {s: x["bytes"] for s, x in links.items()}
    output["resources"] = {name: stats(root, name, usage) for name in usage}
    output["traces"] = {
        role: sampled(root / role / "events.jsonl") for role in ("producer", "relay")
    }
    output["chain"] = [key for key, *_ in canonical(root / "relay/db", anchor)]
    if site == "c":
        output["blocks"] = audit(root / "relay/db", anchor, magic, epoch_slots, snapshots)
        output["pools"] = [
            {k: v["stakeSet"] for k, v in s["pools"].items()} for s in snapshots.values()
        ]
        output["active"] = [s["total"]["stakeSet"] for s in snapshots.values()]
        output["stakeRoots"] = [distribution(s).hex() for s in snapshots.values()]
    write(root / "worker.json", output)
    print("complete", site, len(output["chain"]), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    generate_cmd = commands.add_parser("prepare")
    for name in ("cli", "fixture", "folder"):
        generate_cmd.add_argument(name, type=Path)
    generate_cmd.add_argument("--extended", action="store_true")
    worker = commands.add_parser("trial")
    for name in ("binary", "cli", "fixture", "root"):
        worker.add_argument(name, type=Path)
    worker.add_argument("site", choices=SITES)
    worker.add_argument("mode", choices=("off", "on", "stock"))
    worker.add_argument("start", type=int)
    worker.add_argument("--quick", action="store_true")
    worker.add_argument("--extended", action="store_true")
    worker.add_argument("--cpus", type=int, nargs=8)
    args = vars(parser.parse_args())
    for key, value in args.items():
        if isinstance(value, Path):
            args[key] = value.resolve()
    command = args.pop("command")
    (prepare if command == "prepare" else trial)(**args)
