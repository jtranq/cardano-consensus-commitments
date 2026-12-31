"""Run a short candidate cluster and replay both pre-switch branches in Haskell."""

import argparse
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import cbor2

from divergence import K, run
from cluster import MAGIC, configure, generate, read, write
from measure import block_records
from scenarios import recover, rejected


def freeze(root):
    for branch in ("short", "long"):
        chain = sorted(block_records(root / branch / "db"), key=lambda row: row[1][0])
        if not chain or [x[1][0] for x in chain] != list(range(len(chain))):
            raise ValueError("incomplete frozen branch")
        (root / f"{branch}.cbor").write_bytes(cbor2.dumps([bytes(x[4]) for x in chain]))


def fixtures(cli, work):
    seed = work / "many"
    generate(cli, seed, pools=20)
    configure(seed, work / "conway", MAGIC, k=K)
    # Trigger translation at the boundary instead of injecting directly into Conway.
    root = work / "babbage"
    configure(seed, root, MAGIC, k=K, major=8)
    config = read(root / "config.json")
    config["TestConwayHardForkAtEpoch"] = 1
    write(root / "config.json", config)


def replay(build, work):
    root = work / "branches/fork"
    subprocess.run(
        [
            build / "check-lifecycle",
            root / "config.json",
            root / "short.cbor",
            root / "long.cbor",
            work / "conway/config.json",
            work / "babbage/config.json",
        ],
        timeout=180,
        check=True,
    )


def exercise(build, cli, stock, work, *, successor=False):
    seed = work / "seed"
    generate(cli, seed)
    candidate = build / "honest"
    for label, producer in (("missing", stock), ("wrong", build / "incompatible")):
        result = rejected(candidate, cli, producer, seed, work / label, label == "missing")
        print(label, result["error"], flush=True)
    print("Snapshot", recover(candidate, cli, seed, work / "restart"), flush=True)
    result = run(candidate, cli, work / "branches", on_frozen=freeze)
    print("Rolled back", result["rollbackBlocks"], "blocks and restarted", flush=True)
    fixtures(cli, work)
    replay(build, work)
    if successor:
        path = work / "conway/config.json"
        config = read(path)
        config["TestDijkstraHardForkAtEpoch"] = 1
        write(path, config)
        subprocess.run([build / "check-lifecycle", "--successor", path], check=True, timeout=90)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("build", "cli", "stock"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--successor", action="store_true", help="also check the private Dijkstra transition")
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        exercise(args.build.resolve(), args.cli.resolve(), args.stock.resolve(), Path(folder), successor=args.successor)
