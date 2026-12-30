"""Check the on-disk Conway blocks and join trace events by block hash."""

from collections import Counter
from datetime import datetime
from io import BytesIO
import math
from pathlib import Path
import re
from statistics import median
import sys

import cbor2

from cluster import MAGIC, PAYMENT, events

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from pair_input import combine, h, trie  # noqa: E402
from transactions import transactions  # noqa: E402
from vectors import rows, u64  # noqa: E402


def distribution(snapshot):
    weights = sorted((bytes.fromhex(key), info["stakeSet"]) for key, info in snapshot["pools"].items())
    total = sum(x for _, x in weights)
    if any(len(key) != 28 for key, _ in weights) or len({k for k, _ in weights}) != len(weights):
        raise ValueError("invalid pool identifier")
    if not weights or total != snapshot["total"]["stakeSet"]:
        raise ValueError("incomplete active pool distribution")
    return rows(4, [key + u64(weight) for key, weight in weights], total)


def blocks(db):
    for key, body, header, ids, _ in block_records(db):
        yield key, body, header, ids


def block_records(db):
    # The pinned Conway disk codec is [7, [header, tx bodies, witnesses,
    # metadata, invalid indices]]. Hash the exact header and body bytes.
    paths = sorted((db / "immutable").glob("*.chunk")) + sorted((db / "volatile").glob("blocks-*.dat"))
    seen = set()
    for path in paths:
        data = path.read_bytes()
        stream = BytesIO(data)
        while stream.tell() < len(data):
            offset = stream.tell()
            if stream.read(3) != b"\x82\x07\x85":
                raise ValueError("unexpected disk encoding")
            start = stream.tell()
            body, signature = cbor2.load(stream)
            end = stream.tell()
            key = h(data[start:end]).hex()
            for _ in range(4):
                cbor2.load(stream)
            if key in seen:
                continue
            seen.add(key)
            if not signature or len(body) not in (10, 11):
                raise ValueError("unexpected Praos header")
            if len(body) == 11:
                legacy = cbor2.dumps([body[:10], signature])
                if end - start != len(legacy) + 34 or data[start:end] != cbor2.dumps([body, signature]):
                    raise ValueError("unexpected extension encoding")
            yield key, body, data[start:end], transactions(data, end), memoryview(data)[offset:stream.tell()]


def times(log, kinds):
    result = {k: {} for k in kinds}
    for event in events(log):
        data = event["data"]
        kind = data.get("kind")
        if kind in result:
            result[kind].setdefault(kinds[kind](data), datetime.fromisoformat(event["at"]))
    return result


def micros(end, start):
    elapsed = round((end - start).total_seconds() * 1e6)
    if elapsed < 0:
        raise ValueError("out-of-order timestamps")
    return elapsed


def check(root, trial, magic, snapshots, payments, limit):
    enabled = magic == MAGIC
    stage = times(
        root / "producer/events.jsonl",
        {
            "TraceForgingMempoolSnapshot": lambda e: e["slot"],
            "TraceForgedBlock": lambda e: e["block"],
            "TraceAdoptedBlock": lambda e: e["blockHash"],
        },
    )
    peers = []
    for name in ("relay", "edge"):
        log = root / name / "events.jsonl"
        peers.append(
            times(log, {"ValidCandidate": lambda e: e["block"].split("@")[0]})["ValidCandidate"]
        )
    stake = {e: distribution(s) for e, s in snapshots.items()}
    observed, samples = [], []
    previous = None
    for key, body, raw, ids in sorted(blocks(root / "edge/db"), key=lambda b: b[1][0]):
        height, slot, parent = body[:3]
        if slot >= limit:
            break
        if height != len(samples) or parent != previous:
            raise ValueError(f"disconnected chain at {slot}")
        previous = bytes.fromhex(key)
        epoch = slot // 100
        expected = combine(magic, slot, epoch, trie(ids), stake[epoch])
        if enabled and (len(body) != 11 or body[10] != expected):
            raise ValueError(f"commitment mismatch at {slot}")
        if not enabled and len(body) != 10:
            raise ValueError("control contains a commitment")
        observed.extend(x.hex() for x in ids)
        forge = stage["TraceForgedBlock"][key]
        samples.append(
            dict(
                trial=trial,
                mode="enabled" if enabled else "control",
                height=height,
                slot=slot,
                epoch=epoch,
                txs=len(ids),
                activeLovelace=snapshots[epoch]["total"]["stakeSet"],
                headerBytes=len(raw),
                forgeUs=micros(forge, stage["TraceForgingMempoolSnapshot"][slot]),
                adoptionUs=micros(stage["TraceAdoptedBlock"][key], forge),
                relayUs=micros(peers[0][key], forge),
                edgeUs=micros(peers[1][key], forge),
            )
        )
    if observed != [txid for _, txid in payments]:
        raise ValueError("submitted transactions do not match the edge ledger")
    if {r["epoch"] for r in samples} != {0, 1, 2} or stake[0] != stake[1] or stake[1] == stake[2]:
        raise ValueError("missing expected stake rotation")
    # Only the first epoch's transfers from enterprise funds to delegated
    # addresses should enter the active distribution at the second boundary.
    delta = snapshots[2]["total"]["stakeSet"] - snapshots[0]["total"]["stakeSet"]
    if delta != sum(r["txs"] for r in samples if r["epoch"] == 0) * PAYMENT:
        raise ValueError("active stake change does not match first-epoch payments")
    return samples


def summary(samples):
    def latency(values):
        xs = sorted(values)
        return dict(median=median(xs), p95=xs[math.ceil(len(xs) * 0.95) - 1], maximum=xs[-1])

    def describe(group):
        out = dict(
            blocks=len(group),
            transactions=sum(r["txs"] for r in group),
            headers=Counter(r["headerBytes"] for r in group),
        )
        for field in ("forgeUs", "adoptionUs", "relayUs", "edgeUs"):
            out[field] = latency(r[field] for r in group)
        return out

    result = {}
    for mode in ("control", "enabled"):
        group = [r for r in samples if r["mode"] == mode]
        if group:
            result[mode] = dict(
                all=describe(group),
                nonempty=describe([r for r in group if r["txs"]]),
                trials={
                    i: describe([r for r in group if r["trial"] == i])
                    for i in sorted({r["trial"] for r in group})
                },
            )
    return result


def resources(root, trial, mode, roles=("producer", "relay", "edge")):
    """Report whole runs including startup, shutdown and any trailing blocks."""
    for role in roles:
        stderr = (root / role / "stderr").read_text()

        def extract(pattern):
            matches = re.findall(pattern, stderr)
            if len(matches) != 1:
                raise ValueError(f"missing or ambiguous RTS metric {pattern}")
            return matches[0].replace(",", "")

        yield dict(
            trial=trial,
            mode=mode,
            role=role,
            allocatedBytes=int(extract(r"([0-9,]+) bytes allocated in the heap")),
            maxResidencyBytes=int(extract(r"([0-9,]+) bytes maximum residency")),
            memoryMiB=int(extract(r"(\d+) MiB total memory in use")),
            cpuSeconds=float(extract(r"Total +time +([0-9.]+)s")),
        )
