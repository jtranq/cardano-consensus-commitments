"""Check a signed private epoch crossing and measure the restored stake cache."""

import argparse
import json
from pathlib import Path
from statistics import median
import subprocess
from tempfile import TemporaryDirectory
import time

import cbor2

from integrated import check_genesis, DATA
from cluster import MAGIC, generate, node, ports, query, read, wait_for, write
from long_sync import encode, read_cbor
from measure import block_records, h, rows, u64
from readiness_report import percentile
from testnet import header_fields
from workload import network, populate

SIZES = (0, 1, 90, 179, 180)
EPOCH = 500
ROUNDS = 200
FILES = ["config.json"] + [
    f"{era}-genesis.json"
    for era in ("byron", "shelley", "alonzo", "conway", "dijkstra")
]


def weights():
    values = read(DATA / "weights.json")
    # Give the only signer half the stake so we can obtain 180 blocks
    # before the first boundary. Preserve all pool entries, including zeros.
    values[0] = sum(values[1:])
    return values


def forge(folder, build, cli):
    with TemporaryDirectory() as tmp:
        seed, root = Path(tmp) / "seed", Path(tmp) / "chain"
        generate(cli, seed)
        populate(seed, weights())
        network(seed, seed, root, MAGIC, k=25, slot=0.04, start=int(time.time()) + 25)
        with node(
            build / "honest", seed, root, "producer", ports(1)[0], [], 1, heap_mib=1024
        ) as log:
            wait_for(
                lambda: (query(cli, log, MAGIC, "tip").get("slot") or 0) >= 505,
                100,
                "epoch crossing",
                interval=0.4,
            )
        archive(folder, root)


def archive(folder, root):
    chain = sorted(block_records(root / "producer/db"), key=lambda r: r[1][0])
    public = {name: (root / name).read_bytes() for name in FILES}
    public["blocks.cbor"] = cbor2.dumps([bytes(r[4]) for r in chain])
    check(public)
    encode(folder / "boundary.cbor.gz", public)


def check(public):
    if set(public) != set(FILES + ["blocks.cbor"]):
        raise ValueError("unexpected boundary files")
    check_genesis({"on": public}, modes={MAGIC: "on"})
    genesis = json.loads(public["shelley-genesis.json"])
    a = genesis["extraConfig"]
    pools = {key: 0 for key in a["stakePools"]["data"]}
    for addr, w in a["initialFunds"]["data"].items():
        if len(addr) == 114:
            pools[a["stakeCredentials"]["data"][addr[-56:]]] += w
    if (
        len(pools) != 2875
        or sorted(pools.values(), reverse=True) != weights()
        or genesis["epochLength"] != EPOCH
    ):
        raise ValueError("wrong active distribution or epoch")
    stake = rows(
        4,
        [bytes.fromhex(k) + u64(v) for k, v in sorted(pools.items())],
        sum(pools.values()),
    )
    parent, last, crossing = None, -1, None
    chain = cbor2.loads(public["blocks.cbor"])
    for index, raw in enumerate(chain):
        era, ((header, sig), txs, witnesses, aux, invalid) = cbor2.loads(raw)
        height, slot, prev = header[:3]
        if (
            era != 7
            or height != index
            or prev != parent
            or slot <= last
            or not sig
            or txs
            or witnesses
            or aux
            or invalid
            or header[10:] != header_fields(MAGIC, slot, slot // EPOCH, [], stake)
        ):
            raise ValueError("bad boundary block")
        if slot >= EPOCH and crossing is None:
            crossing = (index, slot)
        parent = h(cbor2.dumps([header, sig]))
        last = slot
    if not crossing or crossing[0] <= max(SIZES) or last >= 2 * EPOCH:
        raise ValueError("insufficient recovery history")
    return dict(
        pools=len(pools),
        blocks=len(chain),
        crossingHeight=crossing[0],
        slot=crossing[1],
        stake=stake.hex(),
    )


def measure(public, build, rounds):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name in [*FILES, "blocks.cbor"]:
            (root / name).write_bytes(public[name])
        output = subprocess.check_output(
            [
                build / "check-lifecycle",
                "--boundary",
                root / "config.json",
                root / "blocks.cbor",
                str(rounds),
            ],
            text=True,
            timeout=180,
        )
    records = []
    for line in output.splitlines():
        if line.startswith("sample "):
            records.append(list(map(int, line.split()[1:])))
    timings(records, rounds)
    return records


def timings(records, rounds=ROUNDS):
    expected = [
        (i, n)
        for i in range(1, rounds + 1)
        for n in (SIZES if i % 2 == 0 else reversed(SIZES))
    ]
    if [(r[0], r[1]) for r in records] != expected:
        raise ValueError("missing or reordered restart samples")
    result = {}
    for n in SIZES:
        group = [r for r in records if r[1] == n]
        for _, _, prefix, cold, cached in group:
            if prefix != (16 * n if n < 180 else 0) or cold <= 0 or cached < 0:
                raise ValueError("wrong prefix or timer")
        result[str(n)] = {
            name: dict(
                medianNs=median(values),
                p99Ns=percentile(values, 0.99),
                zeroTicks=values.count(0),
            )
            for name, values in (
                ("cold", [r[3] for r in group]),
                ("candidate", [r[4] for r in group]),
            )
        }
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument("--generate", type=Path, metavar="CARDANO_CLI")
    cli.add_argument("--build", type=Path)
    cli.add_argument("--smoke", action="store_true")
    args = cli.parse_args()
    if (args.generate or args.smoke) and not args.build:
        cli.error("a fresh run requires --build")
    if args.generate:
        args.folder.mkdir(parents=True, exist_ok=False)
        forge(args.folder, args.build.resolve(), args.generate.resolve())
    public = read_cbor(args.folder, "boundary")
    meta = check(public)
    if args.build:
        records = measure(public, args.build.resolve(), 2 if args.smoke else ROUNDS)
        if args.smoke:
            print("Verified all five snapshot depths and boundary roots")
            raise SystemExit(0)
        encode(args.folder / "samples.cbor.gz", records)
    records = read_cbor(args.folder, "samples")
    summary = dict(**meta, timings=timings(records))
    path = args.folder / "summary.json"
    if args.build:
        write(path, summary)
    elif read(path) != summary:
        raise ValueError("changed boundary results")
    print(
        "Verified",
        len(records),
        "paired derivations and",
        meta["blocks"],
        "private block commitments",
    )
