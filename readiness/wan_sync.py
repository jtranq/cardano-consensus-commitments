"""Compare cold synchronization at the same block count after live production."""

import argparse
from contextlib import ExitStack
from io import BytesIO
from pathlib import Path
import shutil
import time

import cbor2

from wan import fetch_peer, pause_until, snapshot, tip
from cluster import node, read, write, MAGIC, CONTROL
from measure import distribution
from pair_input import h

ORDER = ("0-off", "0-on", "1-on", "1-off")
BASE = 24300


def matched_prefix(records):
    """Use the longest equal block count that all four sources can serve."""
    count = min(len(records[name]["blocks"]) for name in ORDER)
    if count <= 0:
        raise ValueError("empty window")
    tips = {}
    payments = None
    for name in ORDER:
        source = records[name]
        blocks = source["blocks"][:count]
        transactions = [key for block in blocks for key in block["txids"]]
        if any(b["txids"] for b in source["blocks"][count:]) or (
            payments is not None and payments != transactions
        ):
            raise ValueError("equal-height prefixes do not contain the same transfers")
        payments = transactions
        end = blocks[-1]
        tips[name] = dict(
            hash=end["hash"],
            stake=source["stakeRoots"][end["epoch"]],
            epoch=end["epoch"],
            magic=MAGIC if name.endswith("-on") else CONTROL,
        )
    return dict(count=count, transactions=len(payments), tips=tips)


def compare_sync(schedule, samples, repeats=4):
    from statistics import median
    from readiness_report import change

    order = [(i, name) for i in range(repeats) for name in (ORDER if i % 2 == 0 else ORDER[::-1])]
    groups = {key: [] for key in ORDER}
    for (i, name), sample in zip(order, samples, strict=True):
        tip = schedule["tips"][name]
        if (i, name, schedule["count"], tip["hash"], tip["stake"]) != (
            sample["repeat"],
            sample["trial"],
            sample["blocks"],
            sample["tip"],
            sample["stake"],
        ) or min(sample["elapsedUs"], sample["bytes"], sample["resource"]["peakRss"]) <= 0:
            raise ValueError("incorrect sync sample or trial order")
        groups[name].append(sample)
    metrics = {
        k: dict(
            medianUs=median(s["elapsedUs"] for s in g),
            medianRss=median(s["resource"]["peakRss"] for s in g),
            maxRss=max(s["resource"]["peakRss"] for s in g),
            medianBytes=median(s["bytes"] for s in g),
        )
        for k, g in groups.items()
    }
    return dict(
        measurements=metrics,
        percent=[
            {
                key: change(metrics[f"{i}-on"][key], metrics[f"{i}-off"][key])
                for key in metrics["0-on"]
            }
            for i in range(2)
        ],
    )


def prefix(source, destination, chain):
    """Rebuild a disposable volatile store using the exact adopted bytes."""
    if not chain or len(chain) != len(set(chain)):
        raise ValueError("empty or repeated prefix")
    wanted = set(chain)
    encoded = {}
    for folder, glob in (("immutable", "*.chunk"), ("volatile", "blocks-*.dat")):
        for path in sorted((source / folder).glob(glob)):
            data = path.read_bytes()
            stream = BytesIO(data)
            while stream.tell() < len(data):
                begin = stream.tell()
                if stream.read(3) != b"\x82\x07\x85":
                    raise ValueError("unexpected block encoding")
                cbor2.load(stream)
                key = h(data[begin + 3 : stream.tell()]).hex()
                for _ in range(4):
                    cbor2.load(stream)
                if key in wanted:
                    encoded[key] = data[begin : stream.tell()]
    if set(encoded) != wanted:
        raise ValueError("missing prefix blocks")
    (destination / "volatile").mkdir(parents=True)
    shutil.copyfile(source / "protocolMagicId", destination / "protocolMagicId")
    with (destination / "volatile/blocks-0.dat").open("xb") as f:
        for key in chain:
            f.write(encoded[key])


def sources(binary, cli, root, schedule, deadline):
    with ExitStack() as stack:
        for i, name in enumerate(ORDER):
            directory = root / name
            chain = read(directory / "worker.json")["chain"][: schedule["count"]]
            expected = schedule["tips"][name]
            if len(chain) != schedule["count"] or chain[-1] != expected["hash"]:
                raise ValueError("wrong prefix")
            prefix(directory / "relay/db", directory / "source/db", chain)
            log = stack.enter_context(
                node(binary, None, directory, "source", BASE + i, [], ipc=True, heap_mib=2048)
            )
            magic = expected["magic"]
            if (
                tip(cli, log, magic)["hash"] != chain[-1]
                or distribution(snapshot(cli, log, magic)).hex() != expected["stake"]
            ):
                raise ValueError("prefix replay disagreed with live run")
            print("recovered", name, len(chain), flush=True)
        while time.time() < deadline and not (root / "sync.done").exists():
            pause_until(time.time() + 2)


def observer(binary, cli, root, schedule, repeats):
    observations = []
    for repeat in range(repeats):
        for name in ORDER if repeat % 2 == 0 else reversed(ORDER):
            expected = schedule["tips"][name]
            record = fetch_peer(
                binary,
                cli,
                root / name,
                expected["magic"],
                f"cold-{repeat}",
                BASE + ORDER.index(name),
                expected,
                expected["stake"],
                {},
                120,
            )
            record.update(trial=name, repeat=repeat, blocks=schedule["count"])
            observations.append(record)
            write(root / "matched.json", observations)
            print(name, repeat, record["elapsedUs"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=("sources", "observer"))
    for field in ("binary", "cli", "root", "schedule"):
        parser.add_argument(field, type=Path)
    parser.add_argument("--repeats", type=int, default=4)
    parser.add_argument("--seconds", type=int, default=1200)
    args = parser.parse_args()
    common = args.binary.resolve(), args.cli.resolve(), args.root.resolve(), read(args.schedule)
    if args.role == "sources":
        sources(*common, time.time() + args.seconds)
    else:
        observer(*common, args.repeats)
