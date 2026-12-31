"""Recompute the private network commitments and check all three nodes' observations."""

import argparse
import json
from pathlib import Path
from statistics import median

import cbor2

from candidate_network import DATA, DEMAND, MAINNET_OUTPUTS, ROLES, START, STOP, probes
from candidate_report import check_genesis, check_rejection, verify_chain, verify_fork
from candidate_report import verify as verify_network
from cluster import MAGIC, PAYMENT, read, write
from long_sync import read_cbor
from long_sync_report import payment_block
from forge_replay import stake_root
from measure import combine, h, trie
from readiness_report import percentile
from testnet import header_fields
from workload import EPOCH


def no_swap(record):
    before, after = record["before"], record["after"]
    if (
        before["swapKiB"]
        or after["swapKiB"]
        or any(before[k] != after[k] for k in ("pswpin", "pswpout"))
        or after["ticks"] <= before["ticks"]
    ):
        raise ValueError("missing swap-free interval")


def endpoints(live, chain, *, upstream=False):
    headers = chain["headers"]
    roots = live["chain"]["stakeRoots"]
    _, empty = payment_block([])
    points = []
    for height, raw in enumerate(headers + chain["tail"]):
        body, sig = cbor2.loads(raw)
        slot = body[1]
        if height >= len(headers):
            stake = bytes.fromhex(roots[str(slot // EPOCH)])
            if (
                not sig
                or body[0] != height
                or slot <= points[-1]["slot"]
                or body[2].hex() != points[-1]["hash"]
                or tuple(body[6:8]) != empty
                or body[10:]
                != (
                    []
                    if upstream
                    else header_fields(MAGIC, slot, slot // EPOCH, [], stake)
                )
                or cbor2.dumps([body, sig]) != raw
            ):
                raise ValueError("invalid trailing header")
        points.append(dict(block=height, slot=slot, hash=h(raw).hex()))
    if (
        len(headers) < DEMAND + 2
        or live["anchor"] != points[len(headers) - 1]
        or set(chain["active"]) != {p["slot"] // EPOCH for p in points}
    ):
        raise ValueError("missing epoch or different measured prefix")
    return points


def outage(pause, points, height):
    start, end = pause["start"]["block"], pause["end"]["block"]
    if not (
        STOP <= pause["before"] <= start
        and end - start >= START - STOP
        and end <= height == pause["after"] < len(points)
        and points[start] == pause["start"]
        and points[end] == pause["end"]
        and pause["snapshot"] is True
    ):
        raise ValueError("missing snapshot recovery or inconsistent outage")
    return end - start


def site(role, item, live, points):
    no_swap(item)
    keys = probes(live["genesisOutputs"], read(DATA / "weights.json"))
    if (
        item["role"] != role
        or any(
            item[k] != live[k]
            for k in (
                "node",
                "cli",
                "genesisHash",
                "genesisOutputs",
                "heapMiB",
                "anchor",
            )
        )
        or item["markers"] != dict.fromkeys(keys, 2_000_000)
        or len(item["boots"]) != (2 if role == "edge" else 1)
        or any(b["socketSeconds"] <= 0 or b["peakKiB"] <= 0 for b in item["boots"])
    ):
        raise ValueError("different build, setup or UTxO sample")
    summary = dict(peakKiB=max(b["peakKiB"] for b in item["boots"]))
    if role != "producer":
        chain = live["chain"]
        height = item["height"]
        if (
            item["chain"]
            != {
                k: v for k, v in chain.items() if k not in ("stakeRoots", "activeStake")
            }
            or not live["anchor"]["block"] <= height < len(points)
            or points[height]["hash"] != item["tip"]
            or points[height]["slot"] // EPOCH != item["observedEpoch"]
            or chain["stakeRoots"][str(item["observedEpoch"])] != item["observedStake"]
        ):
            raise ValueError("unmatched relay prefix, tip or active stake")
        if role == "edge":
            summary["offlineBlocks"] = outage(item["restart"], points, height)
        if len(item["probes"]) != len(item["boots"]) + 1 or any(
            not 0 < p["minRttUs"] <= p["medianRttUs"] for p in item["probes"]
        ):
            raise ValueError("invalid private path probe")
        summary.update(
            medianProbeRttUs=median(p["medianRttUs"] for p in item["probes"]),
            finalObservedHeight=height,
        )
    times = [v for v in item["latencyUs"] if v is not None]
    if (
        not times
        or min(times) < 0
        or len(item["latencyUs"]) != live["chain"]["measuredBlocks"]
    ):
        raise ValueError("missing or malformed timing observations")
    summary.update(timedBlocks=len(times), p99Us=percentile(times, 0.99))
    if role == "edge":
        earlier = [v for v in item["latencyUs"][:STOP] if v is not None]
        summary["beforeOutage"] = dict(
            blocks=len(earlier),
            p99Us=percentile(earlier, 0.99),
            above20ms=sum(t > 20000 for t in earlier),
        )
    return summary


def initial_weights(genesis):
    # All added dormant outputs are enterprise addresses. The synthetic
    # network has no certificates or withdrawals in the measured prefix.
    extra = genesis["extraConfig"]
    delegates = extra["stakeCredentials"]["data"]
    pools = {bytes.fromhex(pool): 0 for pool in extra["stakePools"]["data"]}

    def credit(address, amount):
        if len(address) != 57 or address[0] != 0:
            raise ValueError("expected a private base address")
        pool = bytes.fromhex(delegates[address[-28:].hex()])
        pools[pool] += amount

    for key, amount in extra["initialFunds"]["data"].items():
        if len(key) == 114:
            credit(bytes.fromhex(key), amount)
        elif len(key) != 58 or not key.startswith("60"):
            raise ValueError("unexpected genesis address")
    return pools


def check_rotation(genesis, chain):
    pools = initial_weights(genesis)
    delegates = genesis["extraConfig"]["stakeCredentials"]["data"]
    if pools != chain["active"][0] or pools != chain["active"][1]:
        raise ValueError("genesis weights do not match the first two epochs")
    cutoff = sum(row["txs"] for row in chain["samples"] if row["epoch"] == 0)
    for batch in chain["payments"]:
        if cutoff <= 0:
            break
        if batch:
            payment = cbor2.loads(batch[0])[0][1][1]
            if payment[1] != PAYMENT:
                raise ValueError("unexpected deposit")
            pools[bytes.fromhex(delegates[payment[0][-28:].hex()])] += payment[1]
            cutoff -= len(batch)
    if pools != chain["active"][2]:
        raise ValueError("deposits do not reproduce the epoch-two pool weights")


def verify_live(root, *, upstream=False):
    live = read(root / "run.json")
    if live["genesisOutputs"] != MAINNET_OUTPUTS:
        raise ValueError("wrong UTxO count")
    chain = read_cbor(root, "chain")
    result = verify_chain(live, chain, upstream=upstream)
    check_rotation(read_cbor(root, "genesis"), chain)
    points = endpoints(live, chain, upstream=upstream)
    result["sites"] = {
        role: site(
            role,
            live if role == "producer" else read(root / f"{role}.json"),
            live,
            points,
        )
        for role in ROLES
    }
    return result


def compare(folder):
    main = folder / "live"
    reference = folder / "control"
    enabled = read(main / "run.json")
    control = read(reference / "run.json")
    a, b = (read_cbor(path, "genesis") for path in (main, reference))
    if (
        a.pop("systemStart") == b.pop("systemStart")
        or a != b
        or enabled["node"] == control["node"]
        or any(enabled[k] != control[k] for k in ("genesisOutputs", "heapMiB", "cli"))
        or enabled["chain"]["txSequenceSha256"] != control["chain"]["txSequenceSha256"]
    ):
        raise ValueError("unmatched control")
    x, y = (read_cbor(path, "chain") for path in (main, reference))
    if any(x[k] != y[k] for k in ("payments", "bad", "model")):
        raise ValueError("different transaction bytes")
    result = verify_live(main)
    result["upstream"] = verify_live(reference, upstream=True)
    changes = {}
    for role, site in result["sites"].items():
        base = result["upstream"]["sites"][role]
        changes[role] = dict(
            p99Us=site["p99Us"] - base["p99Us"],
            peakPercent=round(100 * (site["peakKiB"] / base["peakKiB"] - 1), 4),
        )
    result["difference"] = changes
    return result


def rejection(folder, mode, record):
    missing = mode == "missing"
    check_rejection(record, missing)
    archive = read_cbor(folder, mode + "-rejection")
    raw, event = archive["header"], archive["event"]
    header, signature = cbor2.loads(raw)
    slot = header[1]
    genesis = read_cbor(folder, mode)
    stake = stake_root(initial_weights(genesis))
    _, empty = payment_block([])
    expected = combine(MAGIC, slot, 0, trie([]), stake).hex()
    supplied = None if missing else combine(MAGIC + 1, slot, 0, trie([]), stake).hex()
    if (
        not signature
        or cbor2.dumps([header, signature]) != raw
        or header[0] != 0
        or header[2] is not None
        or not 0 <= slot < genesis["epochLength"]
        or tuple(header[6:8]) != empty
        or header[10:] != ([] if missing else [bytes.fromhex(supplied)])
        or (record["expected"], record["supplied"]) != (expected, supplied)
        or event["kind"] != "InvalidBlock"
        or event["block"]["hash"] != h(raw).hex()
        or event["block"]["slot"] != slot
        or "InvalidCommitment" not in event["error"]
        or expected not in event["error"]
        or (supplied or "Nothing") not in event["error"]
    ):
        raise ValueError("invalid rejection evidence")
    return h(raw).hex()


def check_negatives(folder, live, control):
    record = read(folder / "faults.json")
    if record["stock"] != control or any(
        record[k] != live[k] for k in ("node", "cli", "heapMiB", "genesisOutputs")
    ):
        raise ValueError("inconsistent rejection setup")
    return {
        mode: rejection(folder, mode, record[mode]) for mode in ("missing", "wrong")
    }


def fork_weights(folder):
    data = read_cbor(folder, "fork")
    genesis = read_cbor(folder, "initial")
    initial = initial_weights(genesis)
    if data["initial"] != initial:
        raise ValueError("unexpected starting fork weights")
    delegates = genesis["extraConfig"]["stakeCredentials"]["data"]
    for branch in ("short", "long"):
        pools = initial.copy()
        for raw in data[branch]["payments"]:
            outputs = cbor2.loads(raw)[0][1]
            for output in outputs:
                if len(output[0]) == 57:
                    pools[bytes.fromhex(delegates[output[0][-28:].hex()])] += output[1]
        if pools != data[branch]["final"]:
            raise ValueError("fork payments do not match the final distribution")


def verify_recovery(folder):
    """Check a single candidate with the smaller embedded genesis and no timing arm."""
    live, faults = folder / "live", folder / "faults"
    check_genesis(folder)
    result = verify_network(live)
    check_rotation(read_cbor(live, "genesis"), read_cbor(live, "chain"))
    result["fork"] = verify_fork(faults, read(live / "run.json"))
    fork_weights(faults)
    record = read(faults / "faults.json")
    result["rejected"] = {
        mode: rejection(faults, mode, record[mode]) for mode in ("missing", "wrong")
    }
    return result


def verify(folder, *, regenerate=False):
    if regenerate:
        check_genesis(folder, paired=True)
    result = compare(folder)
    live = read(folder / "live/run.json")
    result["rejected"] = check_negatives(
        folder / "faults", live, result["upstream"]["node"]
    )
    if (folder / "interrupted").exists():
        result["interruptedRejections"] = check_negatives(
            folder / "interrupted", live, result["upstream"]["node"]
        )
    no_swap(read(folder / "faults/faults.json"))
    result["fork"] = verify_fork(folder / "faults", live)
    fork_weights(folder / "faults")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--export", action="store_true")
    parser.add_argument(
        "--recovery", action="store_true", help="single candidate with embedded initial funds"
    )
    parser.add_argument(
        "--regenerate", action="store_true", help="expand and count every initial UTxO"
    )
    args = parser.parse_args()
    if args.recovery:
        result = verify_recovery(args.folder)
    else:
        result = verify(args.folder, regenerate=args.regenerate or args.export)
    path = args.folder / "summary.json"
    if args.export:
        write(path, result)
    if read(path) != result:
        raise ValueError("site report differs from retained records")
    print(json.dumps(result, indent=2))
