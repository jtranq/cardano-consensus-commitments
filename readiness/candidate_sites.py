"""Run one site of the private Plutus trial. Forward loopback ports over SSH."""

import argparse
from contextlib import closing, contextmanager
from hashlib import sha256
import json
from pathlib import Path
import shutil
import socket
import socketserver
from threading import Thread
import time

from candidate_network import (
    DATA,
    DEMAND,
    MAINNET_OUTPUTS,
    ROLES,
    START,
    STOP,
    sample_outputs,
    reject_wrong_answer,
    seed_outputs,
)
from cluster import MAGIC, generate, node, query, read, wait_for, write
from integrated import counters
from linux_trial import digest
from long_sync import encode
from measure import distribution, micros, u64
from scenarios import find_event, has_tip
from script_workload import scripted
from testnet import PUSH, next_adoption, timings
from wan import PORT, canonical, snapshot
from wan_clock import probe, server
from workload import EPOCH, Submission, network, populate

# The coordination port carries only the public producer tip and the end of
# the measured prefix. Both receivers still have to validate the actual chain.
STATUS = PORT + 2


@contextmanager
def publisher(progress):
    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.sendall(json.dumps(progress).encode())

    class Listener(socketserver.TCPServer):
        allow_reuse_address = True

    with Listener(("127.0.0.1", STATUS), Handler) as listener:
        thread = Thread(target=listener.serve_forever, daemon=True)
        thread.start()
        try:
            yield
        finally:
            listener.shutdown()
            thread.join(5)


def status():
    with socket.create_connection(("127.0.0.1", STATUS), timeout=10) as conn:
        with conn.makefile("rb") as stream:
            return json.load(stream)


def prepare(cli, work, delay, slot_ms, repeat=None):
    work.mkdir(mode=0o700)
    seed = work / "seed"
    if repeat is None:
        generate(cli, seed)
        write(work / "details.json", populate(seed, read(DATA / "weights.json")))
    else:
        # Reuse disposable keys only within this isolated test. Both arms
        # must offer the same signatures, inputs and pool identities.
        shutil.copytree(repeat / "seed", seed)
        shutil.copyfile(repeat / "details.json", work / "details.json")
    network(
        seed,
        seed,
        work / "network",
        MAGIC,
        start=int(time.time()) + delay,
        slot=slot_ms / 1000,
    )


def drive(cli, log, work, progress):
    model = query(cli, log, MAGIC, "protocol-parameters")["costModels"]["PlutusV2"]
    batches, bad = scripted(work / "seed", read(work / "details.json"), model, DEMAND)
    snapshots = {}
    deadline = time.monotonic() + 3600
    target = None
    with (
        log.open() as stream,
        closing(Submission(log.parent / "node.socket", MAGIC)) as conn,
    ):
        sent = 0
        for i in range(100000):
            # A fast restore can open the socket well before system start.
            event = wait_for(
                lambda: next_adoption(stream), 600 if i == 0 else 180, "producer stopped"
            )
            epoch = event["slot"] // EPOCH
            if epoch not in snapshots:
                snapshots[epoch] = snapshot(cli, log, MAGIC)
                print("Epoch", epoch, "height", i, flush=True)
            if i < DEMAND:
                for tx in batches[i]:
                    if sent == 1:
                        rejection = reject_wrong_answer(conn, bad)
                    conn.submit(tx.tx)
                    sent += 1
            current = dict(block=i, slot=event["slot"], hash=event["blockHash"])
            if target is None and i >= DEMAND + 1 and epoch >= 2:
                target = current
                print("Measured tip", i, flush=True)
            progress.update(current=current, target=target)
            if target and (work / "release").is_file():
                return (
                    target,
                    snapshots,
                    rejection,
                    dict(
                        model=model,
                        bad=bad.tx,
                        payments=[[tx.tx for tx in b] for b in batches],
                    ),
                )
            if time.monotonic() > deadline:
                break
    raise TimeoutError("no release from controller")


def wait_tip(cli, log, height):
    def check():
        time.sleep(1)
        return has_tip(cli, log, height)

    return wait_for(check, 2400, "receiver behind producer")


def receive(cli, launch, role, count, clock_index=1):
    outage = {}
    rtts = []
    if role == "edge":
        with launch() as log:
            rtts.append(probe(clock_index))
            sample_outputs(cli, log, count, read(DATA / "weights.json"))
            tip = wait_tip(cli, log, STOP)
            outage["before"] = tip["block"]
        # Observe both heights after the edge process has exited. This
        # avoids using the clocks of two machines to infer an outage.
        print("Disconnected", tip["block"], flush=True)
        first = status()["current"]

        def advanced():
            time.sleep(1)
            now = status()["current"]
            return now if now["block"] >= first["block"] + START - STOP else None

        last = wait_for(advanced, 600, "chain did not advance during outage")
        outage.update(start=first, end=last)
        print("Restarting after", last["block"], flush=True)

    with launch() as log:
        rtts.append(probe(clock_index))
        markers = sample_outputs(cli, log, count, read(DATA / "weights.json"))

        def target():
            time.sleep(2)
            return status()["target"]

        anchor = wait_for(target, 2400, "missing measured tip")
        wait_tip(cli, log, anchor["block"])
        for _ in range(5):
            tip = query(cli, log, MAGIC, "tip")
            stake = distribution(snapshot(cli, log, MAGIC))
            end = query(cli, log, MAGIC, "tip")
            if tip["epoch"] == end["epoch"]:
                break
        else:
            raise ValueError("no stable stake observation")
        rtts.append(probe(clock_index))
    if role == "edge":
        outage.update(
            snapshot=bool(find_event(log, "ReplayFromSnapshot")), after=tip["block"]
        )
    return dict(
        anchor=anchor,
        markers=markers,
        restart=outage,
        probes=rtts,
        observedEpoch=tip["epoch"],
        observedStake=stake.hex(),
        tip=tip["hash"],
        height=tip["block"],
    )


def trace(root, role, anchor, final):
    folder = root / role
    events = timings(folder / "events.jsonl")
    if events["InvalidBlock"]:
        raise ValueError("invalid block in live test")
    # Keep the extra signed headers so the relay tips and the outage can
    # be checked even when a restart takes longer than the workload.
    chain = canonical(folder / "db", final)
    n = anchor["block"] + 1
    if chain[n - 1][0] != anchor["hash"]:
        raise ValueError("disconnected measured tip")
    tail = [raw for _, _, raw, _ in chain[n:]]
    signed, txs, commitments = sha256(), sha256(), sha256()
    samples, headers, latency = [], [], []
    for key, body, raw, ids in chain[:n]:
        height, slot = body[:2]
        signed.update(bytes.fromhex(key))
        txs.update(b"".join(ids))
        if len(body) == 11:
            commitments.update(u64(slot) + body[10])
        headers.append(raw)
        samples.append(
            dict(
                height=height,
                slot=slot,
                epoch=slot // EPOCH,
                txs=len(ids),
                bodyBytes=body[6],
                headerBytes=len(raw),
            )
        )
        if role == "producer":
            start, end = (
                events["TraceForgingMempoolSnapshot"].get(slot),
                events["TraceForgedBlock"].get(key),
            )
        else:
            start, end = events[PUSH].get(key), events["ValidCandidate"].get(key)
        latency.append(micros(end, start) if start and end else None)
    record = dict(
        measuredBlocks=len(samples),
        tip=anchor["hash"],
        headerSequenceSha256=signed.hexdigest(),
        txSequenceSha256=txs.hexdigest(),
        commitmentSequenceSha256=commitments.hexdigest()
        if len(chain[0][1]) == 11
        else None,
    )
    return record, samples, headers, latency, tail


def run(
    binary, cli, work, output, role, heap, count, *,
    port=PORT, peer=PORT + 1, clock_index=1, cpus=None, shared_genesis=None,
):
    root = work / "network"
    producing = role == "producer"
    if shared_genesis is None:
        output.mkdir(parents=True)
        key = seed_outputs(
            root,
            count,
            archive=output / "genesis.cbor.gz" if producing else None,
            stream=True,
        )
    else:
        key = read(root / "config.json")["ShelleyGenesisHash"]
        if key != shared_genesis:
            raise ValueError("changed shared genesis")
    before = counters()
    boots = []

    @contextmanager
    def launch():
        usage = {}
        start = time.monotonic()
        with node(
            binary,
            work / "seed",
            root,
            role,
            port,
            [] if producing else [peer],
            1 if producing else None,
            ipc=shared_genesis is not None,
            cpus=cpus,
            usage=usage,
            heap_mib=heap,
            startup_timeout=1800,
            shutdown_timeout=300,
        ) as log:
            elapsed = time.monotonic() - start
            print(role, "socket", round(elapsed, 2), flush=True)
            yield log
        boots.append(dict(socketSeconds=elapsed, peakKiB=usage[role].ru_maxrss))

    if producing:
        progress = dict(current=None, target=None)
        with server(0), publisher(progress), launch() as log:
            markers = sample_outputs(cli, log, count, read(DATA / "weights.json"))
            anchor, snapshots, rejection, archive = drive(cli, log, work, progress)
        result = dict(markers=markers, anchor=anchor, rejection=rejection)
    else:
        result = receive(cli, launch, role, count, clock_index)
    after = counters()
    if any(before[k] != after[k] for k in ("pswpin", "pswpout")):
        raise ValueError("guest swapped")
    anchor = result["anchor"]
    final = progress["current"] if producing else anchor
    chain, samples, headers, latency, tail = trace(root, role, anchor, final)
    if producing:
        active = {
            e: {bytes.fromhex(k): v["stakeSet"] for k, v in s["pools"].items()}
            for e, s in snapshots.items()
        }
        archive.update(samples=samples, headers=headers, active=active, tail=tail)
        encode(output / "chain.cbor.gz", archive)
        chain.update(
            activeStake={e: sum(a.values()) for e, a in active.items()},
            stakeRoots={e: distribution(s).hex() for e, s in snapshots.items()},
        )
    result.update(
        role=role,
        node=digest(binary),
        cli=digest(cli),
        genesisHash=key,
        genesisOutputs=count,
        heapMiB=heap,
        boots=boots,
        before=before,
        after=after,
        chain=chain,
        latencyUs=latency,
    )
    write(output / ("run.json" if producing else role + ".json"), result)
    print("Finished", role, chain["measuredBlocks"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=("prepare", *ROLES))
    for name in ("binary", "cli", "work", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--delay", type=int, default=300)
    parser.add_argument("--slot-ms", type=int, default=10)
    parser.add_argument(
        "--repeat", type=Path, help="prior private producer work directory"
    )
    parser.add_argument("--outputs", type=int, default=MAINNET_OUTPUTS)
    parser.add_argument("--heap-mib", type=int, required=True)
    args = parser.parse_args()
    if args.role == "prepare":
        prepare(
            args.cli.resolve(),
            args.work.resolve(),
            args.delay,
            args.slot_ms,
            args.repeat,
        )
    else:
        run(
            args.binary.resolve(),
            args.cli.resolve(),
            args.work.resolve(),
            args.output.resolve(),
            args.role,
            args.heap_mib,
            args.outputs,
        )
