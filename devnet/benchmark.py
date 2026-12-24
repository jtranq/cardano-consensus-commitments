#!/usr/bin/env python3
"""Run matched Conway networks with a producer and two successive relays."""

import argparse
from contextlib import ExitStack
import csv
from pathlib import Path
import tempfile
import time

from cluster import (
    CONTROL,
    MAGIC,
    configure,
    generate,
    node,
    ports,
    prepare_payments,
    query,
    submit,
    wait_for,
    write,
)
from measure import check, resources, summary

LIMIT = 240
SLOT = 0.2


def trial(binary, cli, seed, control, root, number, magic, payments):
    print(f"Trial {number} on network {magic}", flush=True)
    producer, relay, edge = ports(3)
    start = configure(seed, root, magic, byron_seed=control if magic == CONTROL else seed)
    snapshots = {}
    with ExitStack() as stack:

        def start_node(name, port, peers, pool=None):
            return stack.enter_context(node(binary, seed, root, name, port, peers, pool))

        tx = start_node("producer", producer, [relay], 1)
        start_node("relay", relay, [producer, edge])
        tip = start_node("edge", edge, [relay])
        scheduled = {10 + 4 * i: payments[2 * i : 2 * i + 2] for i in range(48)}
        for slot in sorted({8, 120, 220} | set(scheduled)):
            wait_for(lambda: time.time() >= start + slot * SLOT, 30, f"slot {slot}")
            if slot in scheduled:
                for path, _ in scheduled[slot]:
                    submit(cli, tx, magic, path)
            else:
                epoch = slot // 100
                wait_for(
                    lambda: query(cli, tip, magic, "tip").get("epoch") == epoch, 10, f"epoch {epoch}"
                )
                snapshots[epoch] = query(cli, tip, magic, "stake-snapshot", "--all-stake-pools")
        wait_for(lambda: query(cli, tip, magic, "tip").get("slot", 0) >= LIMIT, 20, "two-hop catchup")
    write(root / "snapshots.json", snapshots)
    samples = check(root, number, magic, snapshots, payments, LIMIT)
    print(f"Checked {len(samples)} blocks and {sum(r['txs'] for r in samples)} payments", flush=True)
    return samples


def run(binary, cli, work, output, rounds):
    work.mkdir(mode=0o700)
    seed, control = work / "seed", work / "control"
    generate(cli, seed)
    generate(cli, control, magic=CONTROL)
    payments = prepare_payments(cli, seed, 96)
    samples, stats = [], []
    for i in range(rounds):
        order = [CONTROL, MAGIC] if i % 2 == 0 else [MAGIC, CONTROL]
        for magic in order:
            root = work / f"{i}-{magic}"
            result = trial(binary, cli, seed, control, root, i + 1, magic, payments)
            stats.extend(resources(root, i + 1, result[0]["mode"]))
            samples.extend(result)
    output.mkdir(parents=True, exist_ok=True)
    for name, data in (("timings.csv", samples), ("resources.csv", stats)):
        with (output / name).open("w") as f:
            writer = csv.DictWriter(f, fieldnames=list(data[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(data)
    write(output / "summary.json", summary(samples))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("cli", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument(
        "--work", type=Path, help="keep test keys and databases in a new, private directory"
    )
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("expected a positive number of rounds")
    with tempfile.TemporaryDirectory() as temp:
        run(
            args.binary.resolve(),
            args.cli.resolve(),
            (args.work or Path(temp) / "run").resolve(),
            args.output,
            args.rounds,
        )
