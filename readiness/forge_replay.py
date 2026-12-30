"""Reforge each recorded live block layout with identical signed payment bytes."""

import argparse
from hashlib import sha256
from itertools import permutations
from pathlib import Path
import platform
import time
import subprocess
from tempfile import TemporaryDirectory

import cbor2

from integrated import ARMS, DATA, ORDER, match_plans
from integrated_report import check_runs, payments
from linux_trial import digest
from long_sync import MODES, encode, read_cbor, vm
from long_sync_report import payment_block
from scheduled import STEP, inspect, run_one
from testnet import MAGIC, CONTROL, generate, populate, read, write, header_fields
from measure import distribution
from workload import EPOCH, K, digest as blake, network

LIVE = DATA / "integrated/live"
CASES = ("cold", "prefix", "single")
ORDERS = tuple(permutations(CASES))


def design():
    for i in range(len(ORDER)):
        for j, source in enumerate(ARMS):
            for case in ORDERS[(i + 2 * j) % len(ORDERS)]:
                for arm in ORDER[(i + j + CASES.index(case)) % len(ORDER)]:
                    yield f"{i}-{source}", case, arm


def layouts():
    rows = read(LIVE / "runs.json")
    check_runs(rows)
    txs = payments(LIVE)
    orders = {}
    for r in rows:
        name = f"{r['index']}-{r['arm']}"
        data = read_cbor(LIVE, name)
        blocks = []
        offset = 0
        for sample, raw in zip(data["samples"], data["headers"], strict=True):
            count = sample["txs"]
            batch = txs[offset : offset + count]
            if (
                count < 0
                or len(batch) != count
                or payment_block(batch)[1] != tuple(cbor2.loads(raw)[0][6:8])
            ):
                raise ValueError("recorded body does not match payments")
            blocks.append(batch)
            offset += count
        if len(blocks) != 130 or blocks[0] or offset != len(txs):
            raise ValueError(
                "expected the complete live schedule with an empty first block"
            )
        orders[name] = blocks
    return orders


def setup(cli, work, payment, *, k=K, components=None, scripted=False):
    """Use disposable block keys. The original payment chain spends its genesis address."""
    seed = work / "seed"
    other = work / "legacy"
    generate(cli, seed)
    generate(cli, other, magic=CONTROL)
    weights = read(DATA / "weights.json")
    wallet, address, balance = populate(seed, weights)
    first = cbor2.loads(payment)[0]
    if scripted:
        # The change is locked by the script. The collateral output returns
        # to the original genesis address that signed the archived payment.
        _, deposit, collateral = first[1]
        source = collateral[0]
    else:
        change, deposit = first[1]
        source = change[0]
    if (
        set(first[0]) != {(blake(source), 0)}
        or sum(output[1] for output in first[1]) + first[2] != balance
    ):
        raise ValueError("wrong initial payment balance or input")
    path = seed / "shelley-genesis.json"
    genesis = read(path)
    extra = genesis["extraConfig"]
    funds = extra["initialFunds"]["data"]
    funds[source.hex()] = funds.pop(wallet)
    recipient = deposit[0].hex()
    funds[recipient] = funds.pop(address)
    credentials = extra["stakeCredentials"]["data"]
    signer = credentials.pop(address[-56:])
    credentials[recipient[-56:]] = signer
    start = int(time.time()) - 3600
    seeds = {MAGIC: seed, CONTROL: other}
    for magic, name in (components or {}).items():
        seeds[magic] = work / ("seed-" + name)
        generate(cli, seeds[magic], magic=magic)
    rosters = {}
    for size in ("full", "single"):
        if size == "single":
            pools = extra["stakePools"]["data"]
            extra["stakePools"]["data"] = {signer: pools[signer]}
            extra["stakeCredentials"]["data"] = {recipient[-56:]: signer}
            extra["initialFunds"]["data"] = {
                source.hex(): balance,
                recipient: sum(weights),
            }
        write(path, genesis)
        stake = {bytes.fromhex(p): 0 for p in extra["stakePools"]["data"]}
        for a, v in extra["initialFunds"]["data"].items():
            if len(a) == 114:
                stake[bytes.fromhex(extra["stakeCredentials"]["data"][a[-56:]])] += v
        rosters[size] = stake
        modes = MODES | (components or {}) if size == "full" else MODES
        for magic, name in modes.items():
            root = work / (size + "-" + name)
            network(seed, seeds[magic], root, magic, k=k, start=start)
            g = read(root / "shelley-genesis.json")
            g.update(activeSlotsCoeff=1, epochLength=EPOCH)
            write(root / "shelley-genesis.json", g)
            config = read(root / "config.json")
            config["ShelleyGenesisHash"] = blake(
                (root / "shelley-genesis.json").read_bytes()
            ).hex()
            write(root / "config.json", config)
    return rosters


def schedule(work, batches):
    folder = work / "payments"
    folder.mkdir(exist_ok=True)
    if len(batches) * STEP >= EPOCH:
        raise ValueError("schedule crosses an epoch")
    for i, batch in enumerate(batches):
        path = folder / f"{i * STEP}.cbor"
        path.write_bytes(
            b"\x9f"
            + b"".join(cbor2.dumps(cbor2.CBORTag(24, tx)) for tx in batch)
            + b"\xff"
        )
    return [[t.hex() for t in payment_block(b)[0]] for b in batches]


def validate_timing(values):
    if len(values) != 5 or any(type(v) is not int or v < 0 for v in values):
        raise ValueError("invalid trace fields")
    duration, allocated, gcs, major, pause = values
    if duration == 0 or not 0 < allocated < 2**63 or major > gcs or (not gcs and pause):
        raise ValueError("invalid forge or allocation measurement")


def trace(text, timings):
    rows = [
        list(map(int, s.split(",")[1:]))
        for s in text.splitlines()
        if s.startswith("forge-stats,")
    ]
    result = []
    for i, (row, t) in enumerate(zip(rows, timings, strict=True)):
        if row[0] != i or t["height"] != i:
            raise ValueError("misaligned forging counters")
        values = [t["forgeNs"], *row[1:]]
        validate_timing(values)
        result.append(values)
    return result


def stake_root(pools):
    return distribution(
        dict(
            total=dict(stakeSet=sum(pools.values())),
            pools={k.hex(): dict(stakeSet=v) for k, v in pools.items()},
        )
    )


def collect(work, binary, case, arm, batches, ids, stake):
    mode = ("single" if case == "single" else "full") + (
        "-on" if arm == "enabled" else "-off"
    )
    with TemporaryDirectory(dir=work) as d:
        dest = Path(d)
        before = vm()
        timings, usage = run_one(binary, work, mode, dest, ids)
        after = vm()
        counters = trace((dest / "stdout").read_text(), timings)
        chain = inspect(dest / "db", ids)
        headers = [b[2] for b in chain]
        bodies = [tuple(b[1][6:8]) for b in chain]
        if bodies != [payment_block(b)[1] for b in batches]:
            raise ValueError("a forged body differs from the recorded workload")
        magic = MAGIC if arm == "enabled" else CONTROL
        commitments = []
        for _, body, _, txs in chain:
            if body[10:] != header_fields(magic, body[1], 0, txs, stake):
                raise ValueError(
                    "forged commitment disagrees with the genesis distribution"
                )
            commitments.extend(body[10:])
        return dict(
            bodies=sha256(b"".join(b[1] for b in bodies)).hexdigest(),
            commitments=commitments,
            timings=counters,
            before=before,
            after=after,
            usage=usage,
            headers=sha256(b"".join(headers)).hexdigest(),
            tip=chain[-1][0],
        )


def run(upstream, candidate, cli, work, output):
    output.mkdir(parents=True)
    work.mkdir(exist_ok=True, parents=True)
    plans = match_plans(
        *(read(p / "dist-newstyle/cache/plan.json") for p in (upstream, candidate))
    )
    bins = {
        "upstream": upstream / "forge-meter",
        "candidate": candidate / "forge-meter",
    }
    if digest(bins["candidate"]) == digest(bins["upstream"]):
        raise ValueError("expected separate upstream and integrated builds")
    write(
        output / "environment.json",
        dict(
            platform=platform.system(),
            cpu=(
                subprocess.check_output(
                    ["sysctl", "-n", "machdep.cpu.brand_string"], text=True
                ).strip()
                if platform.system() == "Darwin"
                else platform.processor()
            ),
            arch=platform.machine(),
            release=platform.release(),
            python=platform.python_version(),
            toolchain=plans["toolchain"],
            commonComponents=len(plans["shared"]),
            cli=digest(cli),
            binaries={k: digest(p) for k, p in bins.items()},
            cliVersion=subprocess.check_output([cli, "--version"], text=True).strip(),
        ),
    )
    orders = layouts()
    with TemporaryDirectory(dir=work) as d:
        root = Path(d)
        rosters = setup(cli, root, payments(LIVE)[0])
        encode(output / "rosters.cbor.gz", rosters)
        roots = {k: stake_root(v) for k, v in rosters.items()}
        rows = []
        for name, case, arm in design():
            print(name, case, arm, flush=True)
            batches = ([[]] if case == "prefix" else []) + orders[name]
            ids = schedule(root, batches)
            result = collect(
                root,
                bins["upstream" if arm == "upstream" else "candidate"],
                case,
                arm,
                batches,
                ids,
                roots["single" if case == "single" else "full"],
            )
            rows.append(dict(source=name, case=case, arm=arm, **result))
            tmp = output / "pending"
            encode(tmp, rows)
            tmp.replace(output / "runs.cbor.gz")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("upstream", "candidate", "cli", "work", "output"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    run(*(v.resolve() for v in vars(args).values()))
