"""Run disposable private Cardano nodes. Only loopback peers are configured."""

from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from hashlib import blake2b
import json
import os
import signal
import socket
import subprocess
import sys
import time

MAGIC = 20261224
CONTROL = 20261225
PAYMENT = 100_000_000


def read(path):
    return json.loads(path.read_text())


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def command(*args, **kwargs):
    run = subprocess.run(
        [str(a) for a in args], capture_output=True, text=True, timeout=60, **kwargs
    )
    if run.returncode:
        raise RuntimeError(f"{args[0]} failed: {run.stderr[-1400:]} {run.stdout[-400:]}")
    return run.stdout.strip()


def wait_for(test, timeout, description, *, interval=0.05):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := test():
            return result
        time.sleep(interval)
    raise TimeoutError(description)


def generate(cli, root, pools=1, magic=MAGIC):
    command(
        cli,
        "conway",
        "genesis",
        "create-testnet-data",
        "--out-dir",
        root,
        "--testnet-magic",
        magic,
        "--pools",
        pools,
        "--stake-delegators",
        20,
        "--genesis-keys",
        2,
        "--utxo-keys",
        1,
        "--total-supply",
        1000000000000000,
        "--delegated-supply",
        800000000000000,
    )


def ports(n):
    with ExitStack() as stack:
        sockets = [stack.enter_context(socket.socket()) for _ in range(n)]
        for s in sockets:
            s.bind(("127.0.0.1", 0))
        return [s.getsockname()[1] for s in sockets]


def configure(seed, root, magic, k=5, slot=0.2, byron_seed=None, start=None, major=10):
    root.mkdir(mode=0o700)
    if start is None:
        start = int(time.time()) + 5
    genesis = read(seed / "shelley-genesis.json")
    genesis.update(
        systemStart=datetime.fromtimestamp(start, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        networkMagic=magic,
        epochLength=k * 20,
        slotLength=slot,
        securityParam=k,
        activeSlotsCoeff=0.5,
        slotsPerKESPeriod=10000,
    )
    genesis["protocolParams"]["protocolVersion"] = dict(major=major, minor=0)
    write(root / "shelley-genesis.json", genesis)
    byron = read((byron_seed or seed) / "byron-genesis.json")
    byron.update(startTime=start)
    if byron["protocolConsts"]["protocolMagic"] != magic:
        raise ValueError("generate Byron delegation certificates under the matching network magic")
    byron["protocolConsts"]["k"] = k
    byron["blockVersionData"]["slotDuration"] = str(round(1000 * slot))
    write(root / "byron-genesis.json", byron)
    for era in ("alonzo", "conway", "dijkstra"):
        name = f"{era}-genesis.json"
        if (seed / name).exists():
            (root / name).write_bytes((seed / name).read_bytes())
    config = dict(
        RequiresNetworkMagic="RequiresMagic",
        ConsensusMode="PraosMode",
        ExperimentalHardForksEnabled=True,
        ExperimentalProtocolsEnabled=True,
        EnableP2P=True,
        PeerSharing=False,
        LedgerDB=dict(
            Backend="V2InMemory",
            QueryBatchSize=100000,
            Snapshots=dict(
                SnapshotInterval=40, RateLimit=1, NumOfDiskSnapshots=2, MinDelay=0, MaxDelay=0
            ),
        ),
        TraceOptions={
            "": dict(backends=["Stdout MachineFormat"], detail="DDetailed", severity="Notice"),
            "Forge.Loop": dict(severity="Info"),
            "Forge.Loop.ForgingMempoolSnapshot": dict(severity="Debug"),
            "ChainDB.AddBlockEvent.AddedToCurrentChain": dict(severity="Info", maxFrequency=1000),
            "ChainDB": dict(severity="Info"),
            "ChainDB.AddBlockEvent.AddBlockValidation": dict(severity="Info"),
            "ChainDB.LedgerEvent.Forker": dict(severity="Silence"),
        },
    )
    config["LastKnownBlockVersion-Major"] = 3
    config["LastKnownBlockVersion-Minor"] = 1
    config["LastKnownBlockVersion-Alt"] = 0
    for era in ("Byron", "Shelley", "Alonzo", "Conway", "Dijkstra"):
        name = era.lower() + "-genesis.json"
        if (root / name).exists():
            config[era + "GenesisFile"] = name
            encoded = (root / name).read_bytes()
            if era == "Byron":
                encoded = json.dumps(byron, sort_keys=True, separators=(",", ":")).encode()
            config[era + "GenesisHash"] = blake2b(encoded, digest_size=32).hexdigest()
    for era in ("Shelley", "Allegra", "Mary", "Alonzo", "Babbage", "Conway"):
        config["Test" + era + "HardForkAtEpoch"] = 0
    write(root / "config.json", config)
    return start


def events(log):
    if log.exists():
        with log.open() as f:
            for line in f:
                if not line.endswith("\n") or not line.startswith("{"):
                    continue
                event = json.loads(line)
                if isinstance(event.get("data"), dict):
                    yield event


def check_cpus(pid, cpus):
    allowed = set(cpus)
    if os.sched_getaffinity(pid) != allowed:
        raise ValueError("unexpected node CPU affinity")
    for tid in os.listdir(f"/proc/{pid}/task"):
        try:
            mask = os.sched_getaffinity(int(tid))
        except ProcessLookupError:
            # A runtime worker can exit between listing and reading its mask.
            continue
        if not mask <= allowed:
            raise ValueError("worker escaped its assigned CPU set")


@contextmanager
def node(
    binary, seed, root, name, port, peers, pool=None, *,
    heap_mib=128, usage=None, ipc=None, eventlog=False, cpus=None, startup_timeout=30,
    shutdown_timeout=20, exit_codes=None,
):
    # SIGINT can leave a macOS node running past the next snapshot or fork.
    # Closing the node's shutdown pipe requests an orderly database close.
    if ipc is None:
        ipc = sys.platform == "darwin"
    folder = root / name
    folder.mkdir(exist_ok=True)
    sock = folder / "node.socket"
    sock.unlink(missing_ok=True)
    access = [dict(address="127.0.0.1", port=p) for p in peers]
    roots = (
        [dict(accessPoints=access, advertise=False, valency=len(access), trustable=True)]
        if access
        else []
    )
    write(folder / "topology.json", dict(localRoots=roots, publicRoots=[], useLedgerAfterSlot=-1))
    args = [
        binary,
        "run",
        "--config",
        "../config.json",
        "--topology",
        "topology.json",
        "--database-path",
        "db",
        "--socket-path",
        "node.socket",
        "--host-addr",
        "127.0.0.1",
        "--port",
        str(port),
    ]
    if pool:
        keys = seed / "pools-keys" / f"pool{pool}"
        args += [
            "--shelley-kes-key",
            keys / "kes.skey",
            "--shelley-vrf-key",
            keys / "vrf.skey",
            "--shelley-operational-certificate",
            keys / "opcert.cert",
        ]
    if ipc:
        args += ["--shutdown-ipc", "0"]
    args += ["+RTS", "-N2", f"-M{heap_mib}m", "-T", "-s"]
    if eventlog:
        args += ["-l-agu", "-olnode.eventlog"]
    args += ["-RTS"]
    if cpus is not None:
        args = ["taskset", "--cpu-list", ",".join(map(str, cpus)), *args]
    log = folder / "events.jsonl"
    with log.open("a") as out, (folder / "stderr").open("a") as err:
        process = subprocess.Popen(
            args, cwd=folder, stdout=out, stderr=err, stdin=subprocess.PIPE if ipc else None
        )
        try:

            def ready():
                if process.poll() is not None:
                    raise RuntimeError(f"{name} exited. Check {folder}/stderr and {log}")
                return sock.exists()

            wait_for(ready, startup_timeout, f"{name} did not create a socket")
            if cpus is not None:
                check_cpus(process.pid, cpus)
            yield log
            if cpus is not None:
                check_cpus(process.pid, cpus)
        finally:
            if process.poll() is None:
                if ipc:
                    process.stdin.close()
                else:
                    process.send_signal(signal.SIGINT)
                try:
                    if usage is None:
                        process.wait(timeout=shutdown_timeout)
                    else:
                        # wait4 attributes the high-water mark to this node
                        # alone. RUSAGE_CHILDREN would include the CLI and peers.
                        def collect():
                            pid, status, stats = os.wait4(process.pid, os.WNOHANG)
                            if not pid:
                                return False
                            process.returncode = os.waitstatus_to_exitcode(status)
                            usage[name] = stats
                            return True

                        wait_for(collect, shutdown_timeout, f"{name} shutdown")
                except (subprocess.TimeoutExpired, TimeoutError):
                    process.kill()
                    process.wait()
                    raise
            if exit_codes is not None:
                exit_codes[name] = process.returncode


def prepare_payments(cli, seed, count, *, dijkstra_from=None):
    """Spend from an enterprise address into an already delegated account."""
    from io import BytesIO
    import cbor2

    genesis = read(seed / "shelley-genesis.json")
    magic = genesis["networkMagic"]
    account = seed / "utxo-keys/utxo1"
    keys = seed / "stake-delegators/delegator1"
    network = ["--testnet-magic", magic]
    wallet = ["--verification-key-file", account / "utxo.vkey", *network]
    source = command(cli, "conway", "genesis", "initial-addr", *wallet)
    txin = command(cli, "conway", "genesis", "initial-txin", *wallet)
    target = command(
        cli,
        "address",
        "build",
        "--payment-verification-key-file",
        keys / "payment.vkey",
        "--stake-verification-key-file",
        keys / "staking.vkey",
        *network,
    )
    funds = genesis["extraConfig"]["initialFunds"]["data"]
    (balance,) = (v for k, v in funds.items() if len(k) == 58)
    fee = 1_000_000
    body = seed / "tx.body"
    result = []
    for i in range(count):
        era = "dijkstra" if dijkstra_from is not None and i >= dijkstra_from else "conway"
        balance -= fee + PAYMENT
        path = seed / f"payment-{i}.signed"
        command(
            cli,
            era,
            "transaction",
            "build-raw",
            "--tx-in",
            txin,
            "--tx-out",
            f"{source}+{balance}",
            "--tx-out",
            f"{target}+{PAYMENT}",
            "--fee",
            fee,
            "--out-file",
            body,
        )
        command(
            cli,
            era,
            "transaction",
            "sign",
            "--tx-body-file",
            body,
            *network,
            "--signing-key-file",
            account / "utxo.skey",
            "--out-file",
            path,
        )
        encoded = bytes.fromhex(read(path)["cborHex"])
        raw = BytesIO(encoded)
        # Dijkstra adds the validity flag only when including a transaction in a block.
        if raw.read(1) != (b"\x83" if era == "dijkstra" else b"\x84"):
            raise ValueError(f"expected a {era} transaction")
        cbor2.load(raw)
        txid = blake2b(encoded[1 : raw.tell()], digest_size=32).hexdigest()
        txin = txid + "#0"
        result.append((path, txid))
    return result


def query(cli, log, magic, name, *args):
    return json.loads(
        command(
            cli,
            "conway",
            "query",
            name,
            *args,
            "--testnet-magic",
            magic,
            "--socket-path",
            log.parent / "node.socket",
        )
    )


def submit(cli, log, magic, tx, *, era="conway"):
    command(
        cli,
        era,
        "transaction",
        "submit",
        "--tx-file",
        tx,
        "--testnet-magic",
        magic,
        "--socket-path",
        log.parent / "node.socket",
    )
