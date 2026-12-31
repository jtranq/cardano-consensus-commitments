"""Offline proof producer and differential replay. No network calls or block replay in the client."""

import argparse
from fractions import Fraction
import gzip
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import platform
import statistics
import subprocess
from time import perf_counter_ns
import tracemalloc
from types import MappingProxyType

import cbor2

from election import Distribution, combine, consensus
from pair_input import MAGIC, trie
from praos import (
    DOMAIN, PRIVATE, Anchor, Chain, Rules, bootstrap, extend, h, header,
    issuer, require, stream, verify_pool,
)
from praos_crypto import BACKEND
from praos_checkpoint import FILE, historical_checkpoint
from transactions import transactions

ARCHIVE = Path(__file__).resolve().parents[1] / "results/readiness/v2"
NONCE_640 = bytes.fromhex("d4d63c8e6d044f2cafceeab6f0908020abf0284fc96fa97ee099a3a0d1d20ac1")


def archive(name):
    file = ARCHIVE / (name + ".cbor.gz")
    data = file.read_bytes()
    expected = dict(reversed(row.split()) for row in (ARCHIVE / "SHA256SUMS").read_text().splitlines())
    require(sha256(data).hexdigest() == expected[file.name], "archive digest")
    return cbor2.loads(gzip.decompress(data))


def split(block):
    require(block[:3] == b"\x82\x07\x85", "Conway block")
    source = BytesIO(block)
    source.seek(3)
    cbor2.load(source)
    return block[3:source.tell()], trie(transactions(block, source.tell()))


def record(raw, tree, state):
    b, _ = cbor2.loads(raw)
    amount, key_hash = tree.entries[issuer(b)]
    return [raw, amount, tree.total, key_hash, state.eta, state.evolving, state.candidate,
            state.lab, state.previous_lab]


def private(trial):
    """Produce sidecars from the fixture. Only the producer reads snapshots or bodies."""
    g = trial["genesis"]
    seed = h((json.dumps(g, indent=2) + "\n").encode())
    pools = g["extraConfig"]["stakePools"]["data"]
    snapshots = trial["snapshot"]["pools"]

    def tree(field):
        return Distribution((bytes.fromhex(p), row[field], bytes.fromhex(pools[p]["vrf"]))
                            for p, row in snapshots.items())

    go, active, mark = (tree(field) for field in ("stakeGo", "stakeSet", "stakeMark"))
    epochs = [go, go, active, mark]
    params = g["protocolParams"]
    view = ["Conway", params["protocolVersion"]["major"], params["maxBlockHeaderSize"],
            params["maxBlockBodySize"]]
    config = [g["networkMagic"], seed, 0, 0, g["epochLength"], g["securityParam"],
              1, 2, g["slotsPerKESPeriod"], g["maxKESEvolutions"], [view] * 3]
    require(g["activeSlotsCoeff"] == 0.5 and config[0] == PRIVATE, "private profile")
    first, *rest = trial["chain"]
    raw, tx = split(first)
    rules = Rules(PRIVATE, seed, 0, 0, config[4], config[5], Fraction(1, 2),
                  config[8], config[9], tuple(map(tuple, config[10])))
    b, sig, e = header(raw, rules)
    initial = Chain(-1, -1, None, 0, seed, seed, seed, b"", b"", MappingProxyType({}))
    pool = issuer(b)
    amount, vrf_hash = go.entries[pool]
    require(e == 0 and h(b[4]) == vrf_hash, "initial issuer")
    first_state = extend(initial, rules, raw, b, sig, e, Fraction(amount, go.total))
    checkpoint = cbor2.dumps([config, raw, tx, go.root, go.root,
                              [seed, first_state.evolving, first_state.candidate, b""],
                              [[pool, b[8][1]]]], canonical=True)
    frames = []
    for block in rest:
        child, tx = split(block)
        body = cbor2.loads(child)[0]
        target = rules.epoch(body[1])
        role = target - e
        tree_at_slot = epochs[target]
        key = issuer(body)
        path = bytes.fromhex(tree_at_slot.opening(key, role))
        frames.append(cbor2.dumps([child, tree_at_slot.entries[key][0], path, tx,
                                   epochs[target + 1].root if role else None]))
        e = target
    return checkpoint, frames, epochs


def framed(packet):
    return len(packet).to_bytes(4, "big") + packet


def measure(samples, headers, proofs, wire, slots, slot_seconds):
    times = sorted(samples)
    elapsed = sum(times) / 1e9
    return dict(steps=len(times), seconds=round(elapsed, 6),
                p50_us=round(statistics.median(times) / 1000, 2),
                p95_us=round(times[(95 * len(times) - 1) // 100] / 1000, 2),
                header_bytes=headers, proof_min=min(proofs), proof_max=max(proofs),
                proof_bytes=sum(proofs), wire_bytes=wire,
                mean_bytes_per_second=round(wire / (slots * slot_seconds), 3))


def memory(run):
    # No producer, retained trace, per-header timing list or input corpus in this interval.
    tracemalloc.start()
    try:
        result = run()
        current, peak = tracemalloc.get_traced_memory()
        return dict(live=current, peak=peak, tip=result.tip.hex())
    finally:
        tracemalloc.stop()


def compare(binary, initial, rows):
    if binary:
        nonces = [initial.eta, initial.evolving, initial.candidate, initial.lab, initial.previous_lab]
        payload = cbor2.dumps([initial.epoch == 639, nonces, list(initial.counters.items()), rows])
        subprocess.run([str(binary.resolve()), "--praos"], input=payload, check=True)


def network(trial, binary=None, export=None):
    cp, frames, trees = private(trial)
    digest = h(DOMAIN + cp)
    state = bootstrap(cp, digest)
    first = state.chain
    rows = [record(cbor2.loads(cp)[1], trees[0], first)] if binary else []
    times, proofs, boundaries = [], [], []
    size = wire = 0
    for packet in frames:
        previous = state.chain.epoch
        start = perf_counter_ns()
        state = state.step(packet, assume_valid_forecasts=True)
        times.append(perf_counter_ns() - start)
        raw, _, proof, _, future = cbor2.loads(packet)
        size += len(raw)
        wire += 4 + len(packet)
        proofs.append(len(proof) + 8 + 32 + (32 if future else 0))
        if binary:
            rows.append(record(raw, trees[state.chain.epoch], state.chain))
        if previous != state.chain.epoch:
            boundaries.append([state.chain.slot, state.chain.eta.hex()])
    tip = state.chain
    require(len(boundaries) == 2 and tip.tip.hex() == trial["tip"], "private tip")
    seed = state.rules.genesis
    compare(binary, Chain(-1, -1, None, 0, seed, seed, seed, b"", b"", MappingProxyType({})), rows)
    encoded = b"".join(map(framed, frames))
    source = BytesIO(encoded)
    mem = memory(lambda: stream(bootstrap(cp, digest), source, assume_valid_forecasts=True).chain)
    require(mem["tip"] == trial["tip"], "stream mismatch")
    if export:
        export.mkdir(parents=True, exist_ok=False)
        (export / "checkpoint.cbor").write_bytes(cp)
        (export / "frames.bin").write_bytes(encoded)
    return dict(checkpoint=digest.hex(), checkpoint_bytes=len(cp), transitions=boundaries,
                python_bytes=mem, **measure(times, size, proofs, wire, tip.slot-first.slot,
                                           trial["genesis"]["slotLength"]))


def history(data, summary, binary=None, *, trace_memory=True):
    """Historical diagnostic only. Never admit ten-field headers to State.step."""
    before, tx = split(data["last"])
    previous = cbor2.loads(before)[0]
    current, future = [
        Distribution((k, v[0], v[1]) for k, v in data["records"][e].items())
        for e in (639, 640)
    ]
    root = combine(MAGIC, previous[1], 639, tx, consensus(639, current.root, future.root))
    require(root.hex() == summary["syntheticRoot"] and h(before).hex() == summary["predecessor"],
            "historical anchor")
    anchor = Anchor(MAGIC, previous[1], 639, root.hex())
    rules = Rules(MAGIC, b"", 639, 190684800, 432000, 2160, Fraction(1, 20),
                  129600, 62, (("Conway", 10, 1100, 90112),) * 2)
    checkpoint = FILE.read_bytes()
    initial = state = historical_checkpoint(checkpoint, before)
    require(initial.tick(640).eta == NONCE_640, "epoch 640 nonce")
    packets, seen = [], {}
    times, proofs, rows = [], [], []
    sizes = wire = increments = rotations = 0
    for raw in data["headers"]:
        preview = cbor2.loads(raw)[0]
        key = issuer(preview)
        amount, _ = future.entries[key]
        path = bytes.fromhex(future.opening(key, 1))
        packet = cbor2.dumps([raw, amount, path])
        if not binary and trace_memory:
            packets.append(packet)
        hot, n, _, _ = preview[8]
        if key in seen:
            rotations += hot != seen[key][0]
            increments += n != seen[key][1]
        seen[key] = (hot, n)
        start = perf_counter_ns()
        state = historical_step(state, packet, rules, anchor, tx, current.root)
        times.append(perf_counter_ns() - start)
        if binary:
            rows.append(record(raw, future, state))
        sizes += len(raw)
        proofs.append(len(path) + 8)
        wire += 4 + len(packet)
    require(state.tip.hex() == summary["tip"] and len(times) == summary["headers"]
            and len(seen) == summary["issuers"], "historical endpoints")
    compare(binary, initial, rows)
    next_nonce = state.tick(641).eta.hex()
    require(next_nonce == "6147d6eb5afd4a425cfb37272d29560556834971e65f919671d2486e66984c18",
            "epoch 641 nonce")

    def replay():
        branch = historical_checkpoint(checkpoint, before)
        for packet in packets:
            branch = historical_step(branch, packet, rules, anchor, tx, current.root)
        return branch

    # Keep the slow allocation pass out of the Haskell differential job.
    mem = None if binary or not trace_memory else memory(replay)
    require(mem is None or mem["tip"] == summary["tip"], "historical memory pass")
    # Counterfactual extended headers, 32-byte tx roots and a one-byte null
    # except for the first frame's 32-byte next root. No CBOR length-class changes.
    projected = wire + (34 + 34 + 1) * len(times) + 33
    return dict(tip=state.tip.hex(), issuers=len(seen), epoch_641_nonce=next_nonce,
                python_bytes=mem, checkpoint_bytes=len(checkpoint),
                starting_counters=len(initial.counters), final_counters=len(state.counters),
                initial_absences=len(seen.keys() - initial.counters.keys()),
                projected_v2_bytes=projected,
                counter_checks=len(times), within_epoch_counter_changes=increments,
                hot_key_changes=rotations, **measure(times, sizes, proofs, wire, 432000, 1))


def historical_step(state, packet, rules, anchor, tx, current):
    raw, amount, path = cbor2.loads(packet)
    body, sig, epoch = header(raw, rules, extended=False)
    proof = dict(txRoot=tx.hex(), otherRoot=current.hex(), opening=path.hex())
    weight = verify_pool(anchor, epoch, issuer(body).hex(), h(body[4]).hex(), amount,
                         int.from_bytes(path[9:17], "big"), proof)
    return extend(state, rules, raw, body, sig, epoch, weight)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--oracle", type=Path, help="v2 check-lifecycle executable")
    cli.add_argument("--export", type=Path, help="fresh directory for standalone inputs")
    args = cli.parse_args()
    summary = json.loads((ARCHIVE / "summary.json").read_bytes())
    report = dict(python=platform.python_version(), machine=platform.machine(), backend=BACKEND,
                  oracle=bool(args.oracle),
                  private=network(archive("network"), args.oracle, args.export),
                  historical=history(archive("mainnet"), summary["mainnet"], args.oracle))
    print(json.dumps(report, indent=2))
