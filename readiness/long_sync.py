"""Measure cold peer synchronization at multiple points on the same signed chain."""

import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import platform
import subprocess
import tempfile
import gzip
from pathlib import Path
import shutil

import cbor2

from scheduled import prepare, run_one, inspect, STEP, PATHS, sync_order
from links import link
from cluster import node, ports, query, wait_for
from measure import distribution, micros, h
from scenarios import find_event
from testnet import MAGIC, CONTROL, PUSH, read, write, timings

BLOCKS = 8194
TXS = 71511
MODES = {CONTROL: "off", MAGIC: "on"}


def encode(path, value):
    path.write_bytes(gzip.compress(cbor2.dumps(value), mtime=0))


def forge(synth, cli, fixture, work, output):
    output.mkdir()
    prepare(cli, fixture, work, count=BLOCKS, modes=MODES)
    ids = read(work / "ids.json")
    if len(ids) != BLOCKS or sum(map(len, ids)) != TXS:
        raise ValueError("unexpected workload")
    shutil.copyfile(fixture / "traffic.csv", output / "traffic.csv")
    payments = [
        [
            tx.value
            for tx in cbor2.loads((work / "payments" / f"{i * STEP}.cbor").read_bytes())
        ]
        for i in range(1, BLOCKS - 1)
    ]
    encode(output / "payments.cbor.gz", payments)
    for magic, mode in MODES.items():
        dest = work / mode / "edge"
        dest.mkdir()
        run_one(synth, work, mode, dest, ids)
        db = dest / "db"
        (db / "protocolMagicId").write_text(str(magic))
        chain = inspect(db, ids)
        encode(output / f"{mode}.cbor.gz", [x[2] for x in chain])
        print("forged", mode, len(chain), chain[-1][0], flush=True)


def restore_prefix(source, destination, chain):
    # Keep complete Conway chunks in the immutable store. Reconstructing a
    # long prefix as one volatile file forces the node to retain the entire
    # fragment during initial chain selection.
    from archive import INDEX
    from wan_sync import prefix

    immutable = destination / "immutable"
    immutable.mkdir(parents=True)
    count = 0
    for index in sorted((source / "immutable").glob("*.secondary")):
        n, remainder = divmod(index.stat().st_size, INDEX.size)
        if remainder:
            raise ValueError("truncated secondary index")
        if n + count > len(chain):
            break
        for suffix in (".chunk", ".primary", ".secondary"):
            path = index.with_suffix(suffix)
            shutil.copyfile(path, immutable / path.name)
        count += n
    if count < len(chain):
        prefix(source, destination, chain[count:])
    else:
        shutil.copyfile(source / "protocolMagicId", destination / "protocolMagicId")
    print("replaying", len(chain), "blocks", flush=True)


def audit(binary, cli, work, output):
    from scheduled import snapshots

    root = work / "on"
    chain = inspect(root / "edge/db", read(work / "ids.json"))
    _, weights = snapshots(binary, cli, root, chain, MAGIC, restore=restore_prefix)
    encode(output / "weights.cbor.gz", weights)
    print("audited", len(weights), "epochs", flush=True)


def vm():
    if platform.system() == "Darwin":
        data = subprocess.check_output(["vm_stat"], text=True)
        fields = dict(row.split(":") for row in data.splitlines() if ":" in row)
        return [int(fields[k].strip(" .")) for k in ("Swapins", "Swapouts")]
    fields = dict(
        line.split() for line in Path("/proc/vmstat").read_text().splitlines()
    )
    return [int(fields[k]) for k in ("pswpin", "pswpout")]


def endpoint(cli, log, magic, tip):
    if query(cli, log, magic, "tip").get("hash") != tip:
        raise ValueError("wrong chain tip")
    snapshot = query(cli, log, magic, "stake-snapshot", "--all-stake-pools")
    return distribution(snapshot).hex()


def progress(log, keys, first_ns, trace=None):
    start = datetime.fromtimestamp(first_ns / 1e9, timezone.utc)
    observed = timings(log)
    if trace is not None:
        pushed = observed[PUSH]
        trace["push"] = [micros(pushed[k], start) if k in pushed else None for k in keys]
    accepted = observed["ValidCandidate"]
    if observed["InvalidBlock"] or not accepted.keys() <= set(keys):
        raise ValueError("invalid or unknown block")
    return [micros(accepted[k], start) if k in accepted else None for k in keys]


def await_validation(log, key):
    # Follow the log instead of launching queries while the peer is syncing.
    match = key.encode() + b"@"
    with log.open("rb") as stream:
        pending = b""

        def validated():
            nonlocal pending
            *lines, pending = (pending + stream.read()).split(b"\n")
            return any(b"ValidCandidate" in line and match in line for line in lines)

        wait_for(validated, 240, "peer failed to validate the source tip")


def measure(
    binary, cli, root, magic, source, keys, role, placement, *, paths=PATHS, trace=None, ledger=None
):
    if trace is not None and ledger is not None:
        raise ValueError("select a single source for ledger timestamps")
    port = ports(1)[0]
    usage = {}
    before = vm()
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        name = Path(tmp).name
        chunks = ([], []) if trace is not None else None
        with link(
            source, *paths[role], cpus=placement.get("proxy"), capture=chunks
        ) as (proxy, stats):
            with node(
                binary,
                None,
                root,
                name,
                port,
                [proxy],
                heap_mib=512,
                usage=usage,
                eventlog=trace is not None,
                cpus=placement.get("peer"),
            ) as log:
                await_validation(log, keys[-1])
                stake = endpoint(cli, log, magic, keys[-1])
        after = vm()
        origin = stats.pop("firstReadNs")
        times = progress(log, keys, origin, trace if trace is not None else ledger)
        if trace is not None:
            from fetch_trace import parse, pauses

            trace.update(parse(chunks, keys, origin))
            trace["gc"] = pauses(Path(tmp) / "node.eventlog", origin)
        record = dict(
            tip=keys[-1],
            stakeRoot=stake,
            elapsedUs=times[-1],
            link=stats,
            peakRss=usage[name].ru_maxrss
            * (1 if platform.system() == "Darwin" else 1024),
            swapIn=after[0] - before[0],
            swapOut=after[1] - before[1],
        )
        if placement:
            from sync_affinity import gc_elapsed

            record["gcSeconds"] = gc_elapsed((Path(tmp) / "stderr").read_text())
            record["cpuSeconds"] = usage[name].ru_utime + usage[name].ru_stime
        return record, times


def read_cbor(folder, name):
    return cbor2.loads(gzip.decompress((folder / f"{name}.cbor.gz").read_bytes()))


def environment(synth, binary, cli):
    from linux_trial import digest

    if platform.system() == "Darwin":
        cpu = subprocess.check_output(
            ["sysctl", "-n", "machdep.cpu.brand_string"], text=True
        ).strip()
    else:
        cpu = next(
            s.split(":", 1)[1].strip()
            for s in Path("/proc/cpuinfo").read_text().splitlines()
            if s.startswith("model name")
        )
    return dict(
        os=platform.system(),
        kernel=platform.release(),
        cpu=cpu,
        python=platform.python_version(),
        nodeSha256=digest(binary),
        synthSha256=digest(synth),
        cliSha256=digest(cli),
    )


def sources(
    stack, binary, cli, work, output, placement, *, listen=None, heap_mib=512, startup_timeout=30
):
    ready = {}
    for magic, mode in MODES.items():
        root = work / mode
        db = root / "edge/db"
        keys = [h(raw).hex() for raw in read_cbor(output, mode)]
        base = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=root)))
        for folder in ("immutable", "volatile"):
            shutil.copytree(db / folder, base / "db" / folder)
        shutil.copyfile(db / "protocolMagicId", base / "db/protocolMagicId")
        port = listen[mode] if listen else ports(1)[0]
        log = stack.enter_context(
            node(
                binary,
                None,
                root,
                base.name,
                port,
                [],
                heap_mib=heap_mib,
                cpus=placement.get(mode),
                startup_timeout=startup_timeout,
            )
        )
        if not find_event(log, "ReplayFromGenesis"):
            raise ValueError("source did not start from genesis")
        stake = endpoint(cli, log, magic, keys[-1])
        ready[mode] = (root, magic, port, keys, stake)
        print("ready", mode, keys[-1], flush=True)
    if ready["off"][-1] != ready["on"][-1]:
        raise ValueError("inconsistent source stake")
    return ready


def trials(synth, binary, cli, work, output, *, cpus=None):
    from sync_affinity import observation, pin

    if (output / "runs.json").exists():
        raise FileExistsError("use a fresh results directory")
    host = environment(synth, binary, cli)
    placement = {}
    if cpus:
        host["isolation"] = pin(cpus)
        placement = host["isolation"]["roles"]
    write(output / "environment.json", host)
    records = []
    with ExitStack() as stack:
        ready = sources(stack, binary, cli, work, output, placement)
        for i, role, mode in sync_order():
            root, magic, port, keys, stake = ready["off" if mode == "repeat" else mode]
            if cpus:
                before = observation()
            record, times = measure(
                binary, cli, root, magic, port, keys, role, placement
            )
            if cpus:
                record.update(before=before, after=observation())
            if record["stakeRoot"] != stake or not times[-1]:
                raise ValueError("peer did not reproduce source results")
            records.append(dict(trial=i, role=role, mode=mode, **record))
            encode(output / f"{i}-{role}-{mode}.cbor.gz", times)
            write(output / "runs.json", records)
            print(i, role, mode, times[-1], times.count(None), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("synth", "binary", "cli", "fixture", "work", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument(
        "--linux-cpus",
        nargs=8,
        type=int,
        metavar="CPU",
        help="Eight distinct physical cores in order: off x2, on x2, peer x2, proxy, driver",
    )
    args = parser.parse_args()
    forge(
        args.synth.resolve(),
        args.cli.resolve(),
        args.fixture,
        args.work.resolve(),
        args.output,
    )
    audit(args.binary.resolve(), args.cli.resolve(), args.work.resolve(), args.output)
    trials(
        args.synth.resolve(),
        args.binary.resolve(),
        args.cli.resolve(),
        args.work.resolve(),
        args.output,
        cpus=args.linux_cpus,
    )
