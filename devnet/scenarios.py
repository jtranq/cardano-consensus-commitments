#!/usr/bin/env python3
"""Test rejection, recovery and chain selection on isolated private networks."""

import argparse
from pathlib import Path
import shutil
import tempfile

from cluster import MAGIC, configure, events, generate, node, ports, query, wait_for, write
from measure import blocks, combine, distribution, trie


def find_event(log, kind):
    return next((e["data"] for e in events(log) if e["data"].get("kind") == kind), None)


def has_tip(cli, log, minimum):
    tip = query(cli, log, MAGIC, "tip")
    height = tip.get("block")
    return tip if isinstance(height, int) and height >= minimum else None


def rejected(binary, cli, peer, seed, root, missing, *, prepare=None, heap_mib=128, k=5):
    configure(seed, root, MAGIC, k=k)
    if prepare is not None:
        prepare(root)
    options = dict(heap_mib=heap_mib, startup_timeout=1800 if prepare else 30,
                   shutdown_timeout=300 if prepare else 20)
    p, r = ports(2)
    with (
        node(binary, seed, root, "validator", r, [p], **options) as validator,
        node(peer, seed, root, "producer", p, [r], 1, **options) as producer,
    ):
        rejection = wait_for(lambda: find_event(validator, "InvalidBlock"), 180 if prepare else 35, "block rejection")
        wait_for(lambda: has_tip(cli, producer, 2), 15, "producer did not extend its chain")
        stake = distribution(query(cli, producer, MAGIC, "stake-snapshot", "--all-stake-pools"))
        tip = query(cli, validator, MAGIC, "tip")
        if (
            tip.get("hash")
            or tip.get("block") is not None
            or any(
                e["data"].get("kind") == "ValidCandidate" and e["data"]["block"] != "genesis (origin)"
                for e in events(validator)
            )
        ):
            raise ValueError("validator adopted the incompatible chain")
    reason = str(rejection["error"])
    if "InvalidCommitment" not in reason or ("Nothing" in reason) != missing:
        raise ValueError(f"unexpected rejection: {reason}")
    key, body, _, ids = min(blocks(producer.parent / "db"), key=lambda b: b[1][0])
    if body[0] != 0 or len(body) != (10 if missing else 11) or key != rejection["block"]["hash"]:
        raise ValueError("rejection does not identify the first signed block")
    expected = combine(MAGIC, body[1], 0, trie(ids), stake)
    if expected.hex() not in reason:
        raise ValueError("validator calculated the wrong expected root")
    if not missing:
        if body[10] != combine(MAGIC + 1, body[1], 0, trie(ids), stake) or body[10].hex() not in reason:
            raise ValueError("incorrect fixture or unexpected supplied root")
    return dict(
        error="InvalidCommitment",
        fields=len(body),
        rejectedHeight=body[0],
        adopted=0,
        expected=expected.hex(),
        supplied=None if missing else body[10].hex(),
    )


def recover(binary, cli, seed, root):
    configure(seed, root, MAGIC, slot=0.1)
    p, r = ports(2)
    with node(binary, seed, root, "producer", p, [r], 1) as producer:
        with node(binary, seed, root, "relay", r, [p]) as log:
            wait_for(lambda: find_event(log, "TookSnapshot"), 40, "ledger snapshot")
            before = wait_for(lambda: has_tip(cli, log, 35), 30, "pre-restart tip")
        wait_for(lambda: has_tip(cli, producer, before["block"] + 5), 20, "blocks during restart")
        with node(binary, seed, root, "relay", r, [p]) as log:
            wait_for(lambda: find_event(log, "ReplayFromSnapshot"), 15, "snapshot reuse")
            after = wait_for(lambda: has_tip(cli, log, before["block"] + 12), 30, "post-restart tip")
    producer_hashes = {key for key, *_ in blocks(producer.parent / "db")}
    if after["hash"] not in producer_hashes or find_event(log, "InvalidBlock"):
        raise ValueError("snapshot restart diverged")
    return dict(before=before["block"], after=after["block"], replayFromSnapshot=True)


def switch(binary, cli, seed, root):
    # Fork a closed database late in epoch zero so both branches can
    # cross the boundary while the common prefix is still rollbackable.
    configure(seed, root, MAGIC, k=40, slot=0.05)
    a, b = ports(2)

    def reached(log, slot):
        tip = has_tip(cli, log, 1)
        return tip if tip and tip["slot"] >= slot else None

    with node(binary, seed, root, "short", a, [], 1) as short:
        wait_for(lambda: reached(short, 720), 70, "shared prefix")
    common, prefix, *_ = max(blocks(root / "short/db"), key=lambda b: b[1][0])
    shutil.copytree(root / "short/db", root / "long/db")
    with node(binary, seed, root, "long", b, [], 2) as long:
        with node(binary, seed, root, "short", a, [], 1) as short:
            initial = wait_for(lambda: reached(short, 800), 20, "epoch transition")
        removed = {key: body for key, body, *_ in blocks(short.parent / "db")}
        wait_for(lambda: has_tip(cli, long, initial["block"] + 6), 40, "long branch")
        with node(binary, seed, root, "short", a, [b]) as short:
            wait_for(lambda: find_event(short, "TraceAddBlockEvent.SwitchedToAFork"), 35, "fork switch")
            final = wait_for(lambda: has_tip(cli, short, initial["block"] + 10), 25, "post-switch tip")
    chain = {key: body for key, body, *_ in blocks(long.parent / "db")}
    if initial["hash"] in chain or final["hash"] not in chain or find_event(short, "InvalidBlock"):
        raise ValueError("unexpected branch after fork switch")
    if common not in chain or initial["epoch"] != 1 or final["epoch"] != 1:
        raise ValueError("fork did not span the epoch boundary")
    for branch in (removed, chain):
        if not any(prefix[1] < b[1] < 800 and b[2] == bytes.fromhex(common) for b in branch.values()):
            raise ValueError("branch did not start in epoch zero")
    return dict(
        commonSlot=prefix[1],
        boundary=800,
        beforeSlot=initial["slot"],
        afterSlot=final["slot"],
        rolledBack=max(b[0] for b in removed.values()) - prefix[0],
        switched=True,
    )


def run(binary, cli, stock, incompatible, work):
    work.mkdir(mode=0o700)
    seed = work / "seed"
    generate(cli, seed)
    results = {}
    for name, peer in [("missing", stock), ("wrong", incompatible)]:
        results[name] = rejected(binary, cli, peer, seed, work / name, name == "missing")
        print(name, results[name], flush=True)
    results["restart"] = recover(binary, cli, seed, work / "restart")
    print("restart", results["restart"], flush=True)
    seed = work / "two"
    generate(cli, seed, pools=2)
    results["fork"] = switch(binary, cli, seed, work / "fork")
    print("fork", results["fork"], flush=True)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("binary", "cli", "stock", "incompatible", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--work", type=Path, help="retain private test files in a new directory")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        result = run(
            args.binary.resolve(),
            args.cli.resolve(),
            args.stock.resolve(),
            args.incompatible.resolve(),
            (args.work or Path(temp) / "run").resolve(),
        )
        args.output.mkdir(parents=True, exist_ok=True)
        write(args.output / "scenarios.json", result)
