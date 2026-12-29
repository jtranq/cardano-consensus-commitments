"""Create or restore a continuous private chain for upstream repeatability tests."""

import argparse
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from fork_runner import schedule
from integrated import DATA, check_genesis
from long_sync import encode, read_cbor
from measure import h
from relay_replay import CONFIG, REPLAY_K, forge, restore, schedule_digest
from testnet import CONTROL, generate, read, write
from workload import EPOCH, SLOT, network, populate, transfers

WARMUP = 256
MEASURED = 10_000
BLOCKS = WARMUP + MEASURED


def traffic():
    with (DATA / "long-sync/traffic.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    if len(rows) != 8192 or sum(int(r["transactions"]) for r in rows) != 71511:
        raise ValueError("unexpected demand profile")
    # Only the demand repeats. Each payment spends new change.
    return (rows + rows)[:BLOCKS]


def generate_chain(folder, cli, meter):
    folder.mkdir()
    with TemporaryDirectory(dir=folder) as tmp:
        work = Path(tmp)
        seed = work / "seed"
        legacy = work / "legacy"
        generate(cli, seed)
        generate(cli, legacy, magic=CONTROL)
        details = populate(seed, read(DATA / "weights.json"))
        demand = traffic()
        path = work / "demand.csv"
        with path.open("w") as out:
            writer = csv.DictWriter(out, fieldnames=demand[0].keys())
            writer.writeheader()
            writer.writerows(demand)
        batches = transfers(cli, seed, details, path, BLOCKS)
        plan = [(i, [p.tx for p in batch]) for i, batch in enumerate(batches)]
        root = work / "full-off"
        network(seed, legacy, root, CONTROL, k=REPLAY_K, start=int(time.time()) - 3600)
        genesis = root / "shelley-genesis.json"
        write(genesis, dict(read(genesis), activeSlotsCoeff=1, epochLength=EPOCH))
        config = root / "config.json"
        write(
            config, dict(read(config), ShelleyGenesisHash=h(genesis.read_bytes()).hex())
        )
        target = work / "signed"
        signed = forge(work, meter, plan, "off", target)
        files = {name: (root / name).read_bytes() for name in CONFIG}
        encode(
            folder / "chain.cbor.gz",
            dict(files=files, headers=signed, payments=[batch for _, batch in plan]),
        )
        if inspect(folder) != schedule(target):
            raise ValueError("changed chain after export")


def inspect(folder, dest=None):
    data = read_cbor(folder, "chain")
    files = data["files"]
    if set(files) != set(CONFIG):
        raise ValueError("unexpected configuration")
    check_genesis({"off": files}, modes={CONTROL: "off"})
    g = json.loads(files["shelley-genesis.json"])
    if (
        g["securityParam"],
        g["slotLength"],
        g["epochLength"],
        g["activeSlotsCoeff"],
    ) != (REPLAY_K, SLOT, EPOCH, 1):
        raise ValueError("wrong private genesis settings")
    extra = g["extraConfig"]
    weights = {pool: 0 for pool in extra["stakePools"]["data"]}
    for address, value in extra["initialFunds"]["data"].items():
        if len(address) == 114:
            pool = extra["stakeCredentials"]["data"][address[-56:]]
            weights[pool] += value
    if sorted(weights.values(), reverse=True) != read(DATA / "weights.json"):
        raise ValueError("unexpected initial stake")
    plan = list(enumerate(data["payments"]))
    if len(plan) != BLOCKS or len(data["headers"]) != BLOCKS:
        raise ValueError("incomplete input chain")
    for (_, batch), row in zip(plan, traffic(), strict=True):
        if len(batch) != int(row["transactions"]):
            raise ValueError("payment count changed")
    args = {"off": files}, plan, "off", data["headers"], None
    key = schedule_digest(*args)
    if dest is not None:
        restore(dest, *args)
        if schedule(dest) != key:
            raise ValueError("restored chain changed")
    return key


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    options = cli.add_mutually_exclusive_group()
    options.add_argument("--generate", type=Path, nargs=2, metavar=("CLI", "METER"))
    options.add_argument("--restore", type=Path)
    args = cli.parse_args()
    if args.generate:
        generate_chain(args.folder.resolve(), *(x.resolve() for x in args.generate))
    else:
        print(inspect(args.folder, args.restore))
