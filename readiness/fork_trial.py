"""Collect complete candidate and selection traces on a private six-node network."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
import time

import cbor2

from wan import (
    CONTROL,
    MAGIC,
    SITES,
    distribution,
    link,
    network,
    node,
    pause_until,
    ports,
    read,
    snapshot,
    submit_batches,
    tip,
    write,
)
from linux_trial import digest
from long_sync import vm
from wan_sync import ORDER

# Preserve the approximate network delay in slots of the three-host trial.
SLOT = 0.025
RTT = {"ab": 30, "ac": 62, "bc": 82}
K = 200
EPOCH = K * 20
SECONDS = 375


def trial(binary, cli, fixture, root, name, quick=False):
    magic = MAGIC if name.endswith("-on") else CONTROL
    duration = 60 if quick else SECONDS
    seed = fixture / "seed"
    start = int(time.time()) + 9
    end = start + duration
    network(
        seed,
        seed if magic == MAGIC else fixture / "control",
        root,
        magic,
        k=K,
        slot=SLOT,
        start=start,
    )
    before = vm()
    meta = dict(
        name=name,
        node=digest(binary),
        cli=digest(cli),
        start=start,
        seconds=duration,
        rtt=RTT,
        epochSlots=EPOCH,
        slotSeconds=SLOT,
        magic=magic,
    )
    print(name, "start", start, flush=True)
    batches = cbor2.loads((fixture / "payments.cbor").read_bytes())
    ids = read(fixture / "ids.json")
    count = 48 if quick else 1024
    producer, relay = {}, {}
    addresses = ports(6)
    histories = {}
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=7) as pool:
        tunnels = {}
        for i, site in enumerate(SITES):
            for j, remote in enumerate(SITES):
                if i == j:
                    continue
                delay = RTT["".join(sorted((site, remote)))]
                tunnels[site + remote], _ = stack.enter_context(
                    link(addresses[j + 3], delay, 0)
                )
        contexts = {
            site + role: stack.enter_context(ExitStack())
            for site in SITES
            for role in "pr"
        }

        def launch(site, role):
            i = SITES.index(site)
            peers = (
                [addresses[3 + i]]
                if role == "p"
                else [addresses[i], *[tunnels[site + r] for r in SITES if r != site]]
            )
            return contexts[site + role].enter_context(
                node(
                    binary,
                    seed,
                    root,
                    site + role,
                    addresses[i if role == "p" else 3 + i],
                    peers,
                    i + 1 if role == "p" else None,
                    heap_mib=768,
                    ipc=True,
                    eventlog=True,
                )
            )

        futures = {key: pool.submit(launch, *key) for key in contexts}
        for (site, role), f in futures.items():
            (producer if role == "p" else relay)[site] = f.result()
        if time.time() >= start + 6:
            raise TimeoutError("late worker")
        payments = pool.submit(
            submit_batches,
            cli,
            start,
            duration,
            batches[:count],
            ids[:count],
            producer["a"],
            magic,
        )
        for epoch in range(int(duration / (EPOCH * SLOT)) + 1):
            pause_until(min(start + (epoch + 0.4) * EPOCH * SLOT, end - 5))
            current = tip(cli, relay["c"], magic)
            if current.get("epoch") != epoch:
                raise ValueError("unexpected snapshot epoch")
            histories[epoch] = snapshot(cli, relay["c"], magic)
            write(root / "snapshots.json", histories)
            print(name, "epoch", epoch, current["block"], flush=True)
        pause_until(end)
        list(pool.map(lambda site: contexts[site + "p"].close(), SITES))
        meta["payments"], meta["reoffers"] = payments.result()
        pause_until(end + 6)
        meta["tips"] = {s: tip(cli, log, magic) for s, log in relay.items()}
        meta["stake"] = {
            s: distribution(snapshot(cli, log, magic)).hex() for s, log in relay.items()
        }
    meta["swapPages"] = [a - b for a, b in zip(vm(), before, strict=True)]
    write(root / "run.json", meta)
    print(
        name,
        "tips",
        [(x["block"], x["hash"][:10]) for x in meta["tips"].values()],
        flush=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("binary", "cli", "fixture", "work"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--quick", action="store_true")
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    for label in ("smoke-on",) if args.quick else ORDER:
        trial(
            args.binary.resolve(),
            args.cli.resolve(),
            args.fixture.resolve(),
            args.work.resolve() / label,
            label,
            args.quick,
        )
