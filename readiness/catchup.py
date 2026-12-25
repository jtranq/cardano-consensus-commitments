"""Sync a fresh peer from each frozen chain without transferring ledger snapshots."""

import argparse
from datetime import datetime, timezone
from pathlib import Path
import platform
import shutil
import tempfile

from testnet import timings
from links import link
from cluster import CONTROL, MAGIC, node, ports, query, read, wait_for, write
from measure import blocks, distribution, micros
from scenarios import find_event


def sync(binary, cli, root, latency, count=None):
    magic = read(root / "shelley-genesis.json")["networkMagic"]
    if magic not in (CONTROL, MAGIC):
        raise ValueError("expected a private trial")
    db = root / "edge/db"
    stored = sorted(blocks(db), key=lambda b: b[1][0])
    if count is not None:
        if not 0 < count <= len(stored) or any(b[3] for b in stored[count:]):
            raise ValueError("invalid prefix or omitted payments")
        stored = stored[:count]
    key, body, *_ = stored[-1]
    src, dst = ports(2)
    usage = {}
    with tempfile.TemporaryDirectory(dir=root) as folder:
        copy = Path(folder) / "db"
        # Restore a source from block files alone. Its replay from genesis
        # also tests cold reconstruction of the cache after restart.
        if count is None:
            for name in ("immutable", "volatile"):
                shutil.copytree(db / name, copy / name)
            shutil.copyfile(db / "protocolMagicId", copy / "protocolMagicId")
        else:
            from wan_sync import prefix

            prefix(db, copy, [b[0] for b in stored])
        with (
            node(binary, None, root, Path(folder).name, src, [], heap_mib=512) as source,
            link(src, *latency) as (port, stats),
            tempfile.TemporaryDirectory(dir=root) as target,
        ):

            def tip(log):
                return query(cli, log, magic, "tip").get("hash")

            def stake(log):
                return distribution(query(cli, log, magic, "stake-snapshot", "--all-stake-pools"))

            if not find_event(source, "ReplayFromGenesis") or tip(source) != key:
                raise ValueError("replay from genesis did not recover tip")
            expected = stake(source)
            name = Path(target).name
            with node(binary, None, root, name, dst, [port], heap_mib=512, usage=usage) as peer:
                wait_for(lambda: tip(peer) == key, 180, "fresh peer did not reach source tip")
                if stake(peer) != expected or find_event(peer, "InvalidBlock"):
                    raise ValueError("synchronized ledger disagrees")
            sample = timings(peer)
            end = sample["ValidCandidate"][key]
            start = datetime.fromtimestamp(stats.pop("firstReadNs") / 1e9, timezone.utc)
            return dict(
                blocks=body[0] + 1,
                slot=body[1],
                tip=key,
                stakeRoot=expected.hex(),
                elapsedUs=micros(end, start),
                peakRss=usage[name].ru_maxrss * (1 if platform.system() == "Darwin" else 1024),
                link=stats,
            )


def run(binary, cli, work, output, rounds, repeats, count=None):
    results = []
    for i in range(rounds):
        for name, latency in (("relay", (90.84, 0.17)), ("edge", (209.39, 2.53))):
            for j in range(repeats):
                order = [CONTROL, MAGIC] if (i + j) % 2 == 0 else [MAGIC, CONTROL]
                for magic in order:
                    result = sync(binary, cli, work / f"{i}-{magic}", latency, count)
                    result.update(
                        trial=i, mode="on" if magic == MAGIC else "off", repeat=j, role=name
                    )
                    results.append(result)
                    print(i, j, name, magic, result["blocks"], result["elapsedUs"], flush=True)
                    write(output / "catchup.json", results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("binary", "cli", "work", "output"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--repeats", type=int, default=2)
    args = parser.parse_args()
    if args.rounds < 1 or args.repeats < 1:
        parser.error("expected positive rounds and repeats")
    run(
        args.binary.resolve(),
        args.cli.resolve(),
        args.work.resolve(),
        args.output,
        args.rounds,
        args.repeats,
    )
