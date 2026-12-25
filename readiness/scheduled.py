"""Generate a fixed private Conway schedule for repeated signed block trials."""

import argparse
import csv
from hashlib import sha256
import gzip
import os
import platform
import shutil
from pathlib import Path
import subprocess
import tempfile
import time

import cbor2

from testnet import (
    MAGIC,
    MODES,
    generate,
    read,
    write,
    network,
    populate,
    transfers,
    header_fields,
)
from workload import EPOCH, SLOT, digest
from measure import blocks, distribution, resources
from cluster import node, ports, query
from wan_sync import prefix
from catchup import sync
from scenarios import find_event

STEP = 42
COUNT = 1026
FIELDS = (
    "height",
    "slot",
    "txs",
    "forgeNs",
    "adoptionNs",
    "collections",
    "majorCollections",
    "gcElapsedNs",
    "allocatedBytes",
    "liveBytes",
    "inUseBytes",
    "largeBytes",
    "slopBytes",
    "fragmentBytes",
)


def prepare(cli, fixture, work, *, count=COUNT, modes=MODES):
    work.mkdir(mode=0o700)
    seed = work / "seed"
    generate(cli, seed)
    weights = read(fixture / "weights.json")
    details = populate(seed, weights)
    batches = transfers(cli, seed, details, fixture / "traffic.csv", count - 2)
    if len(batches) != count - 2:
        raise ValueError("short workload")
    folder = work / "payments"
    folder.mkdir()
    fixed = [[], *batches, []]
    ids = []
    for i, batch in enumerate(fixed):
        # Cardano.Binary's list decoder expects indefinite framing.
        raw = (
            b"\x9f"
            + b"".join(cbor2.dumps(cbor2.CBORTag(24, p.tx)) for p in batch)
            + b"\xff"
        )
        (folder / f"{i * STEP}.cbor").write_bytes(raw)
        ids.append([p.txid.hex() for p in batch])
    write(work / "ids.json", ids)
    # The node needs to see every synthesized slot in its past.
    start = int(time.time()) - max(3600, int(count * STEP * SLOT) + 600)
    for magic, name in modes.items():
        byron = seed if magic == MAGIC else work / f"cert-{name}"
        if byron != seed:
            generate(cli, byron, magic=magic)
        root = work / name
        network(seed, byron, root, magic, start=start)
        path = root / "shelley-genesis.json"
        genesis = read(path)
        genesis["activeSlotsCoeff"] = 1
        write(path, genesis)
        config = read(root / "config.json")
        config["ShelleyGenesisHash"] = digest(path.read_bytes()).hex()
        write(root / "config.json", config)


def command(binary, work, root, dest, count, gc=False):
    keys = work / "seed/pools-keys/pool1"
    return [
        binary,
        "--config",
        root / "config.json",
        "--db",
        dest,
        "--shelley-kes-key",
        keys / "kes.skey",
        "--shelley-vrf-key",
        keys / "vrf.skey",
        "--shelley-operational-certificate",
        keys / "opcert.cert",
        "--schedule",
        work / "payments",
        "--scheduled-blocks",
        str(count),
        *(["--sample-live"] if gc else []),
        "+RTS",
        "-N2",
        "-M512m",
        "-T",
        "-s",
        "-RTS",
    ]


def order():
    # Each configuration occurs twice in every position. Every ordered pair
    # of different configurations occurs twice in adjacent positions.
    modes = ["off", "repeat", "tx", "stake", "on"]
    for i in range(5):
        row = [modes[(i + k) % 5] for k in (0, 1, 4, 2, 3)]
        yield row
        yield row[::-1]


def samples(stdout, ids, collect):
    rows = []
    for line in stdout.splitlines():
        if not line.startswith("scheduled,"):
            continue
        row = dict(zip(FIELDS, map(int, line.split(",")[1:]), strict=True))
        i = len(rows)
        if (row["height"], row["slot"], row["txs"]) != (i, i * STEP, len(ids[i])):
            raise ValueError("changed schedule")
        checkpoint = collect and ((i + 1) % 100 == 0 or i + 1 == len(ids))
        if (
            bool(row["liveBytes"]) != checkpoint
            or min(row["forgeNs"], row["adoptionNs"]) <= 0
        ):
            raise ValueError("bad timing or residency sample")
        rows.append(row)
    if len(rows) != len(ids):
        raise ValueError("incomplete measurements")
    return rows


def run_one(binary, work, mode, target, ids, collect=False, heap=False):
    root = work / mode
    cmd = command(binary, work, root, target / "db", len(ids), collect)
    if heap:
        cmd[-1:-1] = ["-hT", "-i0.1"]
    start = time.monotonic_ns()
    with (target / "stdout").open("w") as out, (target / "stderr").open("w") as err:
        with subprocess.Popen(cmd, stdout=out, stderr=err, cwd=target) as proc:
            _, status, usage = os.wait4(proc.pid, 0)
            proc.returncode = os.waitstatus_to_exitcode(status)
            if proc.returncode:
                raise RuntimeError((target / "stderr").read_text()[:1500])
    elapsed = time.monotonic_ns() - start
    rows = samples((target / "stdout").read_text(), ids, collect)
    (record,) = resources(target.parent, 0, mode, [target.name])
    for k in ("role", "trial", "mode"):
        del record[k]
    record["peakRss"] = usage.ru_maxrss * (1 if platform.system() == "Darwin" else 1024)
    record["elapsedNs"] = elapsed
    return rows, record


def inspect(db, ids):
    chain = sorted(blocks(db), key=lambda b: b[1][0])
    for i, ((_, body, _, txs), expected) in enumerate(zip(chain, ids, strict=True)):
        parent = bytes.fromhex(chain[i - 1][0]) if i else None
        if (
            tuple(body[:3]) != (i, i * STEP, parent)
            or [x.hex() for x in txs] != expected
        ):
            raise ValueError(f"wrong parent, slot or payments at height {i}")
    return chain


def snapshots(binary, cli, root, chain, magic, *, restore=prefix):
    # Recover the active distribution at each epoch from an ordinary node
    # independently opening the signed block prefix without any snapshot.
    ends = {b[1] // EPOCH: i for i, (_, b, _, _) in enumerate(chain)}
    stakes = {}
    weights = {}
    for epoch, i in ends.items():
        with tempfile.TemporaryDirectory(dir=root) as folder:
            base = Path(folder)
            restore(root / "edge/db", base / "db", [x[0] for x in chain[: i + 1]])
            with node(
                binary, None, root, base.name, ports(1)[0], [], heap_mib=512, ipc=True
            ) as log:
                if (
                    not find_event(log, "ReplayFromGenesis")
                    or query(cli, log, magic, "tip").get("hash") != chain[i][0]
                ):
                    raise ValueError("node failed to replay the signed prefix")
                snapshot = query(cli, log, magic, "stake-snapshot", "--all-stake-pools")
                stakes[epoch] = distribution(snapshot)
                weights[epoch] = {
                    bytes.fromhex(key): data["stakeSet"]
                    for key, data in snapshot["pools"].items()
                }
    for _, body, _, txs in chain:
        slot = body[1]
        epoch = slot // EPOCH
        if body[10:] != header_fields(magic, slot, epoch, txs, stakes[epoch]):
            raise ValueError("wrong commitment")
    return stakes, weights


def establish(synth, binary, cli, work, output, ids):
    expected = {}
    reference = None
    for magic, mode in MODES.items():
        root = work / mode
        dest = root / "edge"
        dest.mkdir()
        run_one(synth, work, mode, dest, ids)
        db = dest / "db"
        (db / "protocolMagicId").write_text(str(magic))
        chain = inspect(db, ids)
        stakes, weights = snapshots(binary, cli, root, chain, magic)
        if len(ids) == COUNT and (len(stakes) != 4 or stakes[0] == stakes[2]):
            raise ValueError("stake rotation missing")
        if reference is not None and stakes != reference:
            raise ValueError("different active stakes")
        reference = stakes
        expected[mode] = sha256(b"".join(x[2] for x in chain)).hexdigest()
        record = dict(magic=magic, headers=[x[2] for x in chain], weights=weights)
        (output / f"{mode}.cbor.gz").write_bytes(
            gzip.compress(cbor2.dumps(record), mtime=0)
        )
        print("audited", mode, len(chain), flush=True)
    return expected


def sync_order():
    from itertools import permutations

    # Each configuration occurs twice in each position on each link.
    for i, row in enumerate(permutations(("off", "repeat", "on"))):
        for role in ("near", "far") if i % 2 == 0 else ("far", "near"):
            for mode in row:
                yield i, role, mode


PATHS = {"near": (90.84, 0.17), "far": (209.39, 2.53)}


def measure(synth, work, output, ids, expected, *, diagnostic):
    from linux_trial import counters

    name = "residency" if diagnostic else "timings"
    records = []
    with gzip.open(output / f"{name}.csv.gz", "wt") as stream:
        writer = csv.DictWriter(
            stream, fieldnames=("trial", "mode", *FIELDS), lineterminator="\n"
        )
        writer.writeheader()
        for i, row in enumerate(order()):
            if diagnostic and i >= 2:
                break
            for label in row:
                mode = "off" if label == "repeat" else label
                with tempfile.TemporaryDirectory(dir=work) as folder:
                    dest = Path(folder)
                    start = counters()
                    rows, rec = run_one(
                        synth, work, mode, dest, ids, diagnostic, diagnostic
                    )
                    end = counters()
                    chain = inspect(dest / "db", ids)
                    headers = sha256(b"".join(b[2] for b in chain)).hexdigest()
                    if headers != expected[mode]:
                        raise ValueError("a repeated run changed its signed headers")
                    if diagnostic:
                        (profile,) = dest.glob("*.hp")
                        # The job line contains local paths. Only export samples.
                        data = profile.read_text()
                        body = data[data.index("BEGIN_SAMPLE") :]
                        (output / f"{i}-{label}.hp.gz").write_bytes(
                            gzip.compress(body.encode(), mtime=0)
                        )
                    records.append(
                        dict(
                            trial=i,
                            mode=label,
                            headers=headers,
                            before=start,
                            after=end,
                            **rec,
                        )
                    )
                    for sample in rows:
                        writer.writerow(dict(trial=i, mode=label, **sample))
                    print(
                        name,
                        i,
                        label,
                        rec["peakRss"],
                        rec["maxResidencyBytes"],
                        flush=True,
                    )
            write(output / f"{name}.json", records)


def cold(binary, cli, work, output):
    from linux_trial import counters

    records = []
    for i, role, label in sync_order():
        mode = "off" if label == "repeat" else label
        before = counters()
        result = sync(binary, cli, work / mode, PATHS[role])
        records.append(
            dict(
                trial=i,
                role=role,
                mode=label,
                before=before,
                after=counters(),
                **result,
            )
        )
        write(output / "sync.json", records)
        print("sync", i, role, label, result["blocks"], result["elapsedUs"], flush=True)


def main(synth, binary, cli, fixture, work, output, reuse=None):
    from linux_trial import digest as file_digest

    output.mkdir()
    if reuse is None:
        prepare(cli, fixture, work)
    else:
        # Retain the exact credentials, genesis timestamps and signed payments.
        # Rebuild each chain in an empty database for the candidate revision.
        work.mkdir(mode=0o700)
        for name in ("seed", "payments"):
            shutil.copytree(reuse / name, work / name)
        shutil.copyfile(reuse / "ids.json", work / "ids.json")
        for mode in MODES.values():
            (work / mode).mkdir()
            for path in (reuse / mode).glob("*.json"):
                shutil.copyfile(path, work / mode / path.name)
    ids = read(work / "ids.json")
    if sum(map(len, ids)) != 8919:
        raise ValueError("unexpected transaction count")
    payments = [
        [
            tx.value
            for tx in cbor2.loads((work / "payments" / f"{i * STEP}.cbor").read_bytes())
        ]
        for i in range(1, COUNT - 1)
    ]
    (output / "payments.cbor.gz").write_bytes(
        gzip.compress(cbor2.dumps(payments), mtime=0)
    )
    encoded = cbor2.dumps([[bytes.fromhex(k) for k in batch] for batch in ids])
    (output / "ids.cbor.gz").write_bytes(gzip.compress(encoded, mtime=0))
    cpu = next(
        s
        for s in Path("/proc/cpuinfo").read_text().splitlines()
        if s.startswith("model name")
    )
    write(
        output / "environment.json",
        dict(
            cpu=cpu.split(":", 1)[1].strip(),
            kernel=platform.release(),
            python=platform.python_version(),
            affinity=sorted(os.sched_getaffinity(0)),
            memoryLimit=Path("/sys/fs/cgroup/memory.max").read_text().strip(),
            cpuLimit=Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
            synthSha256=file_digest(synth),
            nodeSha256=file_digest(binary),
            cliSha256=file_digest(cli),
        ),
    )
    expected = establish(synth, binary, cli, work, output, ids)
    measure(synth, work, output, ids, expected, diagnostic=False)
    measure(synth, work, output, ids, expected, diagnostic=True)
    cold(binary, cli, work, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("synth", "binary", "cli", "fixture", "work", "output"):
        parser.add_argument(key, type=lambda p: Path(p).resolve())
    parser.add_argument("--reuse", type=Path, help="prior private work directory")
    main(**vars(parser.parse_args()))
