"""Check signed header inputs and compare repeated measurements by schedule."""

import argparse
import csv
import gzip
from hashlib import sha256
from pathlib import Path
from statistics import median

import cbor2

from scheduled import COUNT, STEP, EPOCH, FIELDS, order, sync_order, PATHS
from measure import distribution, h
from testnet import MODES, header_fields, read, write
from readiness_report import percentile, change
from wan_report import check_payments


def load(folder, name):
    return gzip.decompress((folder / name).read_bytes())


def check_chain(record, ids, magic):
    last = (len(ids) - 1) * STEP // EPOCH
    if last < 2 or record["magic"] != magic or set(record["weights"]) != set(range(last + 1)):
        raise ValueError("unexpected network or epochs")
    stakes = {}
    for epoch, pools in record["weights"].items():
        snapshot = dict(
            total={"stakeSet": sum(pools.values())},
            pools={k.hex(): {"stakeSet": v} for k, v in pools.items()},
        )
        stakes[epoch] = distribution(snapshot)
    if stakes[0] != stakes[1] or stakes[0] == stakes[2]:
        raise ValueError("missing delayed stake change")
    before, after = (sum(record["weights"][e].values()) for e in (0, 2))
    if (
        after - before
        != sum(bool(batch) for i, batch in enumerate(ids) if i * STEP < EPOCH)
        * 100_000_000
    ):
        raise ValueError("active stake differs from deposits")
    parent = None
    bodies = []
    for i, (raw, batch) in enumerate(zip(record["headers"], ids, strict=True)):
        body, signature = cbor2.loads(raw)
        slot = i * STEP
        epoch = slot // EPOCH
        if tuple(body[:3]) != (i, slot, parent) or not signature:
            raise ValueError("broken schedule or chain")
        if body[10:] != header_fields(magic, slot, epoch, batch, stakes[epoch]):
            raise ValueError("invalid commitment")
        if cbor2.dumps([body, signature]) != raw:
            raise ValueError("unexpected header encoding")
        bodies.append((body[6], body[7]))
        parent = h(raw)
    return bodies, dict(
        headers=sha256(b"".join(record["headers"])).hexdigest(),
        tip=parent.hex(),
        stakeRoot=stakes[last].hex(),
        bytes=sum(map(len, record["headers"])),
    )


def verify(folder, ids):
    if len(ids) != COUNT or ids[0] or ids[-1]:
        raise ValueError("wrong workload length")
    check_payments(
        load(folder, "payments.cbor.gz"),
        [[key.hex() for key in batch] for batch in ids[1:-1]],
    )
    chains = {}
    reference = None
    for magic, mode in MODES.items():
        record = cbor2.loads(load(folder, mode + ".cbor.gz"))
        bodies, chains[mode] = check_chain(record, ids, magic)
        if sorted(record["weights"][0].values(), reverse=True) != read(
            folder.parent / "weights.json"
        ):
            raise ValueError("incorrect initial distribution")
        if reference is not None and reference != (bodies, record["weights"]):
            raise ValueError("different block body hashes or stake snapshots")
        reference = bodies, record["weights"]
    return chains


def bounds(values):
    return dict(min=min(values), median=median(values), max=max(values))


def differences(base, other):
    return {
        k: other[k] - base[k] if k.endswith("Ns") else change(other[k], base[k])
        for k in base
    }


def compare(groups):
    results = []
    for group in groups:
        results.append(
            {
                m: differences(group["off"], values)
                for m, values in group.items()
                if m != "off"
            }
        )
    summary = {}
    for mode in results[0]:
        summary[mode] = {
            k: bounds([p[mode][k] for p in results]) for k in results[0][mode]
        }
    return dict(raw=groups, paired=results, ranges=summary)


def check_run(r, key, chains):
    mode = key[-1]
    chain = chains["off" if mode == "repeat" else mode]
    if (r["trial"], r["mode"]) != (key[0], mode):
        raise ValueError("unexpected run order")
    for sample in (r["before"], r["after"]):
        if sample["swapBytes"] or sample["swapLimit"] != "0":
            raise ValueError("swap enabled")
    if any(
        r["before"][k] != r["after"][k] for k in ("pswpin", "pswpout", "nrThrottled")
    ):
        raise ValueError("swap or CPU throttling during measurement")
    return chain


def heap_samples(data):
    """Summarize sampled constructor bytes, excluding indirectly held objects."""
    current = None
    peak = None
    max_direct = 0
    count = 0
    for line in data.splitlines():
        if line.startswith("BEGIN_SAMPLE "):
            if current is not None:
                raise ValueError("nested heap sample")
            current = {}
        elif line.startswith("END_SAMPLE "):
            if current is None:
                raise ValueError("unmatched sample")
            if current:
                count += 1
                direct = sum(v for k, v in current.items() if ".Commitment." in k)
                max_direct = max(max_direct, direct)
                if peak is None or sum(current.values()) > sum(peak.values()):
                    peak = current
            current = None
        else:
            label, size = line.split("\t")
            if current is None or int(size) < 0:
                raise ValueError("unexpected heap data")
            current[label] = current.get(label, 0) + int(size)
    if not peak or current is not None:
        raise ValueError("missing or partial heap profile")
    return dict(
        samples=count,
        maxDirectBytes=max_direct,
        sampledPeakBytes=sum(peak.values()),
        largest=dict(sorted(peak.items(), key=lambda item: -item[1])[:8]),
    )


def live(folder, chains, ids, diagnostic):
    kind = "residency" if diagnostic else "timings"
    data = read(folder / f"{kind}.json")
    cases = list(order())[: 2 if diagnostic else 10]
    groups = [{} for _ in cases]
    expected = [(i, m) for i, row in enumerate(cases) for m in row]
    with gzip.open(folder / f"{kind}.csv.gz", "rt") as f:
        rows = csv.DictReader(f)
        for key, r in zip(expected, data, strict=True):
            i, mode = key
            if r["headers"] != check_run(r, key, chains)["headers"]:
                raise ValueError("signed headers differ from fixture")
            trial = []
            for j, batch in enumerate(ids):
                row = next(rows)
                if (int(row["trial"]), row["mode"]) != key:
                    raise ValueError("timing order mismatch")
                v = {k: int(row[k]) for k in FIELDS}
                if (v["height"], v["slot"], v["txs"]) != (j, j * STEP, len(batch)):
                    raise ValueError("unexpected schedule")
                if min(v["forgeNs"], v["adoptionNs"]) <= 0 or bool(v["liveBytes"]) != (
                    diagnostic and ((j + 1) % 100 == 0 or j + 1 == COUNT)
                ):
                    raise ValueError("invalid sample")
                trial.append(v)
            metrics = {
                k: r[k] for k in ("peakRss", "maxResidencyBytes", "allocatedBytes")
            }
            if diagnostic:
                metrics.update(
                    {k: max(t[k] for t in trial) for k in ("liveBytes", "inUseBytes")}
                )
            else:
                metrics.update(
                    {
                        k: percentile([v[k] for v in trial], 0.99)
                        for k in ("forgeNs", "adoptionNs")
                    }
                )
                metrics["elapsed"] = r["elapsedNs"]
            groups[i][mode] = metrics
        if next(rows, None) is not None:
            raise ValueError("extra rows")
    result = compare(groups)
    if diagnostic:
        result["heap"] = {
            f"{i}-{mode}": heap_samples(load(folder, f"{i}-{mode}.hp.gz").decode())
            for i, mode in expected
        }
    return result


def cold(folder, chains):
    groups = {k: [{} for _ in range(6)] for k in PATHS}
    for key, r in zip(sync_order(), read(folder / "sync.json"), strict=True):
        i, role, mode = key
        chain = check_run(r, key, chains)
        if (r["role"], r["blocks"], r["slot"], r["tip"], r["stakeRoot"]) != (
            role,
            COUNT,
            (COUNT - 1) * STEP,
            chain["tip"],
            chain["stakeRoot"],
        ) or (r["link"]["targetRttMs"], r["link"]["oneWayJitterMs"]) != PATHS[role]:
            raise ValueError("unexpected link or sync endpoint")
        groups[role][i][mode] = dict(elapsedUs=r["elapsedUs"], peakRss=r["peakRss"])
    return {k: compare(v) for k, v in groups.items()}


def report(folder, inputs=None):
    inputs = inputs or folder
    ids = cbor2.loads(load(inputs, "ids.cbor.gz"))
    chains = verify(inputs, ids)
    return dict(
        chains=chains,
        timings=live(folder, chains, ids, False),
        residency=live(folder, chains, ids, True),
        sync=cold(folder, chains),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--write", action="store_true")
    p.add_argument("--inputs", type=Path, help="shared signed fixture directory")
    args = p.parse_args()
    result = report(args.folder, args.inputs)
    path = args.folder / "summary.json"
    if args.write:
        write(path, result)
    elif result != read(path):
        raise ValueError("published summary differs")
    else:
        print("Verified all four header sequences and the scheduled trials.")
