"""Verify the integrated pilot archives and summarize within-round contrasts."""

import argparse
import csv
from hashlib import sha256
import itertools
from pathlib import Path
from statistics import median

import cbor2

from integrated import ARMS, DATA, DEMAND, ORDER, PLACEMENT, SIGNED, check_genesis
from long_sync import BLOCKS, read_cbor
from long_sync_report import payment_block, verify
from measure import distribution, h, u64
from readiness_report import change, percentile
from scheduled_report import load
from testnet import CONTROL, MAGIC, ROLES, header_fields, read, write
from wan_report import check_payments
from workload import EPOCH

CONTRASTS = (("enabled", "upstream"), ("disabled", "upstream"), ("enabled", "disabled"))


def verify_host(host, workload, order=ORDER):
    roles = PLACEMENT[workload]
    cpus = list(itertools.chain.from_iterable(roles.values()))
    if (
        host["workload"] != workload
        or host["placement"] != roles
        or not set(cpus) <= set(host["allowed"])
        or host["order"] != list(map(list, order))
    ):
        raise ValueError("wrong workload, CPU assignment or order")
    binary = host["binaries"]
    if (
        binary["disabled"] != binary["enabled"]
        or binary["upstream"] == binary["enabled"]
    ):
        raise ValueError("wrong control or candidate binaries")


def check_runs(runs, order=ORDER):
    schedule = [(i, arm) for i, arms in enumerate(order) for arm in arms]
    if [(row["index"], row["arm"]) for row in runs] != schedule:
        raise ValueError("incomplete or reordered trial")
    previous = None
    for row in runs:
        a, b = row["before"], row["after"]
        if (
            a["swapKiB"]
            or b["swapKiB"]
            or any(a[k] != b[k] for k in ("pswpin", "pswpout"))
        ):
            raise ValueError("guest swap activity")
        if previous and (
            any(a[k] < previous[k] for k in ("ticks", "steal"))
            or any(a[k] != previous[k] for k in ("pswpin", "pswpout"))
        ):
            raise ValueError("guest counter reset or paging between runs")
        if (
            b["ticks"] <= a["ticks"]
            or not 0 <= b["steal"] - a["steal"] <= b["ticks"] - a["ticks"]
        ):
            raise ValueError("invalid guest CPU counters")
        previous = b


def durations(starts, ends):
    observed = []
    for start, end in zip(starts, ends, strict=True):
        if any(t is not None and (type(t) is not int or t < 0) for t in (start, end)):
            raise ValueError("invalid validation timestamps")
        if start is None or end is None:
            continue
        if not 0 <= start <= end:
            raise ValueError("invalid validation timestamps")
        observed.append(end - start)
    return observed


def sync_record(folder, row, chains):
    i, arm = row["index"], row["arm"]
    mode = "on" if arm == "enabled" else "off"
    times, pushes = read_cbor(folder, f"{i}-{arm}")
    if len(times) != BLOCKS or not times[-1] or len(pushes) != BLOCKS:
        raise ValueError("truncated receiver timeline")
    # Batched validation need not emit an event for an intermediate checkpoint.
    observed = [t for t in times if t is not None]
    if (
        min(observed) <= 0
        or observed != sorted(observed)
        or times[-1] != row["elapsedUs"]
    ):
        raise ValueError("invalid synchronization timeline")
    if any(row[k] != chains[mode][k] for k in ("tip", "stakeRoot")):
        raise ValueError("receiver endpoint mismatch")
    link = row["link"]
    if (
        link["cpus"] != PLACEMENT["sync"]["proxy"]
        or (link["targetRttMs"], link["oneWayJitterMs"], link["mbps"])
        != (90.84, 0.17, 100)
        or row["swapIn"]
        or row["swapOut"]
    ):
        raise ValueError("wrong link or paging during synchronization")
    intervals = durations(pushes, times)
    return dict(
        syncUs=row["elapsedUs"],
        peakRss=row["peakRss"],
        cpuSeconds=row["cpuSeconds"],
        bytes=link["bytes"],
        validationP99Us=percentile(intervals, 0.99),
    ), len(intervals)


def payments(folder):
    raw = load(folder, "payments.cbor.gz")
    batches = cbor2.loads(raw)
    with (DATA / "traffic.csv").open() as f:
        counts = [int(r["transactions"]) for r in csv.DictReader(f)][:DEMAND]
    if counts != list(map(len, batches)):
        raise ValueError("wrong live demand")
    ids = [[tx.hex() for tx in payment_block(b)[0]] for b in batches]
    check_payments(raw, ids, counts=(DEMAND, sum(counts)))
    return list(itertools.chain.from_iterable(batches))


def signed_blocks(record, active, headers, samples, txs, magic):
    weights = read(DATA / "weights.json")
    if sorted(active[0].values(), reverse=True) != weights:
        raise ValueError("different initial stake")
    if record["activeStake"] != {str(k): sum(v.values()) for k, v in active.items()}:
        raise ValueError("active stake total mismatch")
    roots = {}
    for epoch, pools in active.items():
        roots[epoch] = distribution(
            dict(
                total=dict(stakeSet=sum(pools.values())),
                pools={k.hex(): dict(stakeSet=v) for k, v in pools.items()},
            )
        )
    if record["stakeRoots"] != {str(k): v.hex() for k, v in roots.items()}:
        raise ValueError("stake root mismatch")
    parent, cursor, previous = None, 0, -1
    header_hashes, ids_hash, commitments = sha256(), sha256(), sha256()
    for i, (raw, sample) in enumerate(zip(headers, samples, strict=True)):
        body, sig = cbor2.loads(raw)
        slot, count = sample["slot"], sample["txs"]
        if (
            not sig
            or slot <= previous
            or count < 0
            or body[:3] != [i, slot, parent]
            or cbor2.dumps([body, sig]) != raw
        ):
            raise ValueError("invalid signed chain")
        if (sample["height"], sample["headerBytes"], sample["epoch"]) != (
            i,
            len(raw),
            slot // EPOCH,
        ):
            raise ValueError("live block metadata mismatch")
        batch = txs[cursor : cursor + count]
        ids, expected = payment_block(batch)
        if (
            len(ids) != count
            or expected != tuple(body[6:8])
            or sample["bodyBytes"] != body[6]
        ):
            raise ValueError("live transaction order or body mismatch")
        if body[10:] != header_fields(
            magic, slot, slot // EPOCH, ids, roots[slot // EPOCH]
        ):
            raise ValueError("incorrect live commitment")
        if magic == MAGIC:
            commitments.update(u64(slot) + body[10])
        previous, parent = slot, h(raw)
        cursor += count
        header_hashes.update(parent)
        ids_hash.update(b"".join(ids))
    if (
        not samples
        or cursor != len(txs)
        or parent.hex() != record["tip"]
        or header_hashes.hexdigest() != record["headerSequenceSha256"]
        or ids_hash.hexdigest() != record["txSequenceSha256"]
        or (commitments.hexdigest() if magic == MAGIC else None)
        != record["commitmentSequenceSha256"]
        or len(samples) != record["measuredBlocks"]
    ):
        raise ValueError("live chain digest mismatch")


def live_record(folder, row, txs):
    i, arm = row["index"], row["arm"]
    magic = MAGIC if arm in ("enabled", "previous") else CONTROL
    data = read_cbor(folder, f"{i}-{arm}")
    samples = data["samples"]
    signed_blocks(row["chain"], data["active"], data["headers"], samples, txs, magic)
    if any(
        (s["trial"], s["mode"]) != (i, "on" if magic == MAGIC else "off")
        for s in samples
    ):
        raise ValueError("wrong live sample labels")
    resources = {r["role"]: r for r in row["resources"]}
    if (
        len(row["resources"]) != len(ROLES)
        or set(resources) != set(ROLES)
        or any(
            (r["trial"], r["mode"]) != (i, samples[0]["mode"])
            for r in resources.values()
        )
    ):
        raise ValueError("incorrect live roles")
    for role, proxy, rtt, jitter in (
        ("relay", "near", 90.84, 0.17),
        ("edge", "far", 209.39, 2.53),
    ):
        link = row["links"][role]
        if (
            link["cpus"] != PLACEMENT["live"][proxy]
            or not link["bytes"]
            or (link["targetRttMs"], link["oneWayJitterMs"], link["mbps"])
            != (rtt, jitter, 100)
        ):
            raise ValueError("unused or mismatched live link")
    result = {role + "PeakRss": r["peakRss"] for role, r in resources.items()}
    counts = {"blocks": len(samples)}
    for key in ("forge", "relayValidation", "edgeValidation"):
        values = [s[key + "Us"] for s in samples if s[key + "Us"] is not None]
        if (
            not values
            or any(type(x) is not int or x < 0 for x in values)
            or (key == "forge" and len(values) != len(samples))
        ):
            raise ValueError("invalid live interval")
        result[key + "P99Us"] = percentile(values, 0.99)
        counts[key] = len(values)
    return result, counts


def compare(records, contrasts=CONTRASTS):
    by_round = {}
    for i, arm, metrics in records:
        by_round.setdefault(i, {})[arm] = metrics
    out = {}
    for treatment, base in contrasts:
        effects = {}
        for key in records[0][2]:
            deltas = []
            for group in by_round.values():
                x, y = group[treatment][key], group[base][key]
                deltas.append((x - y) / 1000 if key.endswith("P99Us") else change(x, y))
            limit = (
                1
                if key == "syncUs" or key.endswith("P99Us")
                else 2
                if key.lower().endswith("peakrss")
                else None
            )
            effects[key] = dict(
                unit="ms" if key.endswith("P99Us") else "%",
                paired=deltas,
                median=median(deltas),
                maximum=max(deltas),
                misses=sum(d >= limit for d in deltas) if limit else None,
            )
        out[treatment + "Vs" + base.title()] = effects
    return out


def live_inputs(runs, arms=ARMS):
    initial = {r["chain"]["stakeRoots"]["0"] for r in runs}
    payments = {r["chain"]["txSequenceSha256"] for r in runs}
    if len(initial) != 1 or len(payments) != 1:
        raise ValueError("different initial stake or transaction sequence")
    # A directory inventory can expose a new store. It cannot prove that
    # the contents of existing stores have the same layout or size.
    entries = {
        arm: sorted(
            {
                name
                for row in runs
                if row["arm"] == arm
                for r in row["resources"]
                for name in r["dbEntries"].split()
            }
        )
        for arm in arms
    }
    return dict(
        initialStakeRoot=initial.pop(),
        txSequenceSha256=payments.pop(),
        databaseEntries=entries,
        addedEntries=sorted(set(entries["enabled"]) - set(entries["upstream"])),
    )


def summarize(folder, workload):
    host = read(folder / "host.json")
    verify_host(host, workload)
    runs = read(folder / "runs.json")
    check_runs(runs)
    inputs = verify(SIGNED)["chains"] if workload == "sync" else payments(folder)
    process = sync_record if workload == "sync" else live_record
    records, coverage, steal = [], [], []
    for row in runs:
        metrics, n = process(folder, row, inputs)
        records.append([row["index"], row["arm"], metrics])
        coverage.append(n)
        a, b = row["before"], row["after"]
        steal.append(100 * (b["steal"] - a["steal"]) / (b["ticks"] - a["ticks"]))
    return dict(
        workload=workload,
        liveInputs=live_inputs(runs) if workload == "live" else None,
        rounds=len(ORDER),
        observations=len(runs),
        blocksPerPeer=BLOCKS if workload == "sync" else None,
        measurements=records,
        coverage=coverage,
        guestStealPct=steal,
        comparisons=compare(records),
    )


def verify_inputs(folder):
    check_genesis(read_cbor(folder, "genesis"))
    sync, live = folder / "sync", folder / "live"
    hosts = [read(d / "host.json") for d in (sync, live)]
    for field in ("cpu", "memKiB", "kernel", "python", "binaries", "versions", "cli"):
        if hosts[0][field] != hosts[1][field]:
            raise ValueError("machine or binaries changed between workloads")
    plan = read_cbor(sync, "components")
    if (
        plan != read_cbor(live, "components")
        or not plan["shared"]
        or plan["added"] != ["cardano-commitment-poc", "0.1.0.0", "lib", [], []]
        or plan["added"] in plan["shared"]
    ):
        raise ValueError("inconsistent build plans")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--export", action="store_true")
    args = parser.parse_args()
    verify_inputs(args.folder)
    for workload in PLACEMENT:
        result = summarize(args.folder / workload, workload)
        path = args.folder / workload / "summary.json"
        if args.export:
            write(path, result)
        elif read(path) != result:
            raise ValueError("published comparison differs from the retained inputs")
        print(
            f"Verified {result['observations']} {workload} runs across {len(ARMS)} arms."
        )
