"""Run the combined private node through script traffic, stake rotation and a relay outage."""

import argparse
from contextlib import ExitStack, closing
from hashlib import blake2b, file_digest
import json
from pathlib import Path
from shutil import copyfile
import platform
from tempfile import TemporaryDirectory

import cbor2

from audit_network import chain
from cluster import MAGIC, generate, node, ports, query, read, wait_for, write
from integrated import DATA
from links import link
from linux_trial import digest
from long_sync import encode
from measure import blocks, distribution, h
from scenarios import find_event
from script_workload import scripted
from testnet import ROLES, check, next_adoption
from workload import EPOCH, Submission, network, populate

STOP, START = 830, 894
DEMAND = 1024
MAINNET_OUTPUTS = 10_734_520


def dormant(i):
    return b"\x60" + h(b"dormant" + i.to_bytes(8, "big"))[:28]


def probes(count, weights):
    n = count - 1 - sum(bool(value) for value in weights)
    if n < 3:
        raise ValueError("need three dormant UTxOs")
    return [h(dormant(i)).hex() + "#0" for i in (0, n // 2, n - 1)]


def sample_outputs(cli, log, count, weights, *, magic=MAGIC):
    keys = probes(count, weights)
    args = [v for key in keys for v in ("--tx-in", key)]
    outputs = query(cli, log, magic, "utxo", *args, "--output-json")
    if set(outputs) != set(keys) or any(
        output["value"] != {"lovelace": 2_000_000} for output in outputs.values()
    ):
        raise ValueError("missing dormant output")
    return dict.fromkeys(keys, 2_000_000)


def check_outputs(cli, logs, count, weights):
    return {role: sample_outputs(cli, logs[role], count, weights) for role in ROLES}


def seed_outputs(root, count, *, archive=None, stream=False):
    """Add dormant enterprise outputs without changing delegated stake."""
    path = root / "shelley-genesis.json"
    genesis = read(path)
    if archive is not None:
        encode(archive, genesis)
    if count == MAINNET_OUTPUTS:
        # At this scale the 2 ADA dormant outputs and the three-pool fork
        # allocation together exceed the CLI's smaller test supply.
        genesis["maxLovelaceSupply"] = 45_000_000_000_000_000
    funds = genesis["extraConfig"]["initialFunds"]["data"]
    extra = count - len(funds)
    if (
        extra < 0
        or sum(funds.values()) + extra * 2_000_000 > genesis["maxLovelaceSupply"]
    ):
        raise ValueError("output count outside fixture limits")
    # Keep the Python driver's memory independent of the extra output count.
    marker = "EXTRA_OUTPUTS"
    funds[marker] = 0
    payload = root / "funds.json" if stream else path
    left, right = json.dumps(funds if stream else genesis, separators=(",", ":")).split(
        ',"EXTRA_OUTPUTS":0'
    )
    with payload.open("w") as out:
        out.write(left)
        for i in range(extra):
            address = dormant(i).hex()
            out.write(',"' + address + '":2000000')
        out.write(right)
    if stream:
        # The ledger verifies the file hash as it streams the initial funds.
        # Include that reference in the genesis before hashing the genesis.
        with payload.open("rb") as f:
            key = file_digest(f, lambda: blake2b(digest_size=32)).hexdigest()
        genesis["extraConfig"]["initialFunds"] = dict(file=[payload.name], hash=key)
        write(path, genesis)
    config = read(root / "config.json")

    with path.open("rb") as f:
        config["ShelleyGenesisHash"] = file_digest(
            f, lambda: blake2b(digest_size=32)
        ).hexdigest()
    write(root / "config.json", config)
    return config["ShelleyGenesisHash"]


def reject_wrong_answer(conn, bad):
    response = conn.exchange(6, [0, [6, cbor2.CBORTag(24, bad.tx)]])
    reason = str(response)
    if (
        response[0] != 2
        or "PlutusV2 script failed" not in reason
        or "overspending" in reason
        or "CekError" not in reason
    ):
        raise ValueError("expected script evaluation failure")
    return "PlutusV2 evaluation failed"


def run(binary, cli, output, work, count, heap):
    seed = work / "seed"
    generate(cli, seed)
    weights = read(DATA / "weights.json")
    details = populate(seed, weights)
    root = work / "network"
    network(seed, seed, root, MAGIC)
    genesis_hash = seed_outputs(root, count, archive=work / "genesis.cbor.gz")
    addresses = dict(zip(ROLES, ports(3), strict=True))
    logs = {}
    snapshots = {}
    pauses = {}
    with ExitStack() as stack:

        def launch(role, peers, pool=None):
            return node(
                binary,
                seed,
                root,
                role,
                addresses[role],
                peers,
                pool,
                heap_mib=heap,
                startup_timeout=900,
            )

        near, near_stats = stack.enter_context(link(addresses["producer"], 90.84, 0.17))
        far, far_stats = stack.enter_context(link(addresses["producer"], 209.39, 2.53))
        logs["relay"] = stack.enter_context(launch("relay", [near]))
        edge = stack.enter_context(ExitStack())
        logs["edge"] = edge.enter_context(launch("edge", [far]))
        producer = logs["producer"] = stack.enter_context(launch("producer", [], 1))
        markers = check_outputs(cli, logs, count, weights)
        params = query(cli, producer, MAGIC, "protocol-parameters")
        model = params["costModels"]["PlutusV2"]
        batches, bad = scripted(seed, details, model, DEMAND)
        print("Ready", count, "genesis outputs", flush=True)
        with (
            producer.open() as stream,
            closing(Submission(producer.parent / "node.socket", MAGIC)) as conn,
        ):
            cursor = sent = 0
            while True:
                adopted = wait_for(
                    lambda: next_adoption(stream), 90, "producer stopped"
                )
                epoch = adopted["slot"] // EPOCH
                if epoch not in snapshots:
                    snapshots[epoch] = query(
                        cli, producer, MAGIC, "stake-snapshot", "--all-stake-pools"
                    )
                    print("Epoch", epoch, "batch", cursor, flush=True)
                if cursor == STOP:
                    tip = query(cli, logs["edge"], MAGIC, "tip")
                    pauses["before"] = tip["block"]
                    edge.close()
                    print("Stopped edge", tip["block"], flush=True)
                if cursor == START:
                    pauses["offlineTip"] = query(cli, producer, MAGIC, "tip")["block"]
                    logs["edge"] = edge.enter_context(launch("edge", [far]))
                    print("Restarted edge", pauses["offlineTip"], flush=True)
                if cursor < DEMAND:
                    for p in batches[cursor]:
                        if sent == 1:
                            rejection = reject_wrong_answer(conn, bad)
                        conn.submit(p.tx)
                        sent += 1
                if cursor >= DEMAND + 1 and epoch >= 2:
                    break
                if cursor > DEMAND + 1024:
                    raise TimeoutError("missing second epoch transition")
                cursor += 1
        end = adopted["slot"]
        for role in ROLES[1:]:
            log = logs[role]
            wait_for(
                lambda: (query(cli, log, MAGIC, "tip").get("slot") or 0) >= end,
                180,
                "relay did not catch up",
            )
            snap = query(cli, log, MAGIC, "stake-snapshot", "--all-stake-pools")
            if distribution(snap) != distribution(snapshots[epoch]):
                raise ValueError("relay stake does not match producer")
        pauses["after"] = query(cli, logs["edge"], MAGIC, "tip")["block"]
        pauses["snapshot"] = bool(find_event(logs["edge"], "ReplayFromSnapshot"))
        for stats in (near_stats, far_stats):
            stats.pop("firstReadNs", None)
    write(root / "snapshots.json", snapshots)
    samples = check(root, MAGIC, weights, batches, snapshots, end, 0)
    active = {
        e: {bytes.fromhex(k): v["stakeSet"] for k, v in s["pools"].items()}
        for e, s in snapshots.items()
    }
    headers = sorted(blocks(root / "producer/db"), key=lambda b: b[1][0])
    output.mkdir(parents=True)
    copyfile(work / "genesis.cbor.gz", output / "genesis.cbor.gz")
    write(output / "probes.json", markers)
    encode(
        output / "chain.cbor.gz",
        dict(
            samples=samples,
            headers=[b[2] for b in headers[: len(samples)]],
            active=active,
            payments=[[p.tx for p in b] for b in batches],
            bad=bad.tx,
            model=model,
        ),
    )
    record = dict(
        system=platform.system(),
        arch=platform.machine(),
        node=digest(binary),
        cli=digest(cli),
        genesisHash=genesis_hash,
        genesisOutputs=count,
        heapMiB=heap,
        rejection=rejection,
        restart=pauses,
        links=dict(relay=near_stats, edge=far_stats),
        chain=chain(root, samples, MAGIC, EPOCH),
    )
    write(output / "run.json", record)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("binary", "cli", "output"):
        cli.add_argument(name, type=Path)
    cli.add_argument("--outputs", type=int, required=True)
    cli.add_argument("--heap-mib", type=int, required=True)
    cli.add_argument("--work", type=Path)
    args = cli.parse_args()
    if args.output.exists():
        cli.error("use a new output directory")
    if args.work:
        args.work.mkdir(mode=0o700)
    with TemporaryDirectory() as tmp:
        run(
            args.binary.resolve(),
            args.cli.resolve(),
            args.output.resolve(),
            (args.work or Path(tmp)).resolve(),
            args.outputs,
            args.heap_mib,
        )
