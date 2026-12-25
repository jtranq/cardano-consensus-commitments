"""Verify the cold WAN comparisons separately from the live three-site experiment."""

import argparse
import csv
import gzip
from datetime import datetime
from pathlib import Path
from statistics import median

import cbor2

from long_sync_report import measurements, verify, bounds, peer_costs, payment_block
from sync_affinity import check_host, check_observations
from sync_plot import plot
from wan_long import PATHS, read, write, sync_order
from wan_report import load, pack, report, ORDER, SITES


def check_build(first, other):
    if any(first[k] != other[k] for k in ("nodeSha256", "cliSha256")):
        raise ValueError("inconsistent binaries")


def check_cold_order(records):
    previous = None
    for trial, row in zip(sync_order(), records, strict=True):
        if trial != (row["trial"], row["role"], row["mode"]):
            raise ValueError("unexpected peer order")
        start, stop = [
            datetime.fromisoformat(row[k]["utc"]) for k in ("before", "after")
        ]
        if row["elapsedUs"] <= 0:
            raise ValueError("nonpositive interval")
        if previous is not None and previous >= start:
            raise ValueError("overlapping trials")
        if row["elapsedUs"] > (stop - start).total_seconds() * 1e6:
            raise ValueError("timing outside peer lifetime")
        previous = stop


def check_attempts(attempts, runs):
    # A retry has its own row. Never assign a failed peer the retry's time.
    index = 0
    failed = {role: [] for role in PATHS}
    previous = None
    for attempt in attempts:
        if index >= len(runs) or attempt["index"] != index:
            raise ValueError("unexpected attempt index")
        row = runs[index]
        if any(attempt[k] != row[k] for k in ("trial", "role", "mode")):
            raise ValueError("unexpected attempt configuration")
        start = datetime.fromisoformat(attempt["launchUtc"])
        if previous is not None and start <= previous:
            raise ValueError("attempt order")
        previous = start
        if attempt["outcome"] == "timeout":
            if attempt.get("timeoutSeconds") != 240 or "elapsedUs" in attempt:
                raise ValueError("invalid timeout record")
            failed[row["role"]].append(index)
        elif (
            attempt["outcome"] == "complete"
            and attempt["elapsedUs"] == row["elapsedUs"]
        ):
            index += 1
        else:
            raise ValueError("inconsistent attempt result")
    if index != len(runs):
        raise ValueError("incomplete attempt list")
    return failed


def cold(folder):
    source = read(folder / "source.json")
    data = verify(folder)
    for mode, chain in data["chains"].items():
        if any(chain[k] != source["expected"][mode][k] for k in ("tip", "stakeRoot")):
            raise ValueError("source tip or active stake disagreement")
    runs = read(folder / "runs.json")
    check_cold_order(runs)
    failures = check_attempts(read(folder / "attempts.json"), runs)
    data.update(measurements(folder, data["chains"], paths=PATHS))
    data["source"] = check_observations(
        source["plan"], [source["before"], source["after"]], report_host_swap=True
    )
    for role in PATHS:
        receiver = read(folder / f"{role}.json")
        check_build(source["host"], receiver)
        subset = [r for r in runs if r["role"] == role]
        info = data["links"][role]
        info["host"] = check_host(receiver["plan"], subset, report_host_swap=True)
        probes = [r["probe"]["minRttUs"] for r in subset]
        if min(probes) <= 0:
            raise ValueError("invalid route probe")
        info["rttUs"] = bounds(probes)
        info["timeoutIndices"] = failures[role]
        affected = {runs[i]["trial"] for i in failures[role]}
        clean = [
            r["combined"]
            for i, r in enumerate(info["8194"]["paired"])
            if i not in affected
        ]
        info["medianPctWithoutRetriedRounds"] = median(clean) if clean else None
        info["resources"] = {}
    for role, field, delta, pct in peer_costs(runs):
        data["links"][role]["resources"][field] = dict(delta=delta, percent=pct)
    return data


def check_bodies(blocks, payments):
    offset = 0
    for block in blocks:
        end = offset + len(block["txids"])
        header, _ = cbor2.loads(bytes.fromhex(block["header"]))
        ids, body = payment_block(payments[offset:end])
        if [key.hex() for key in ids] != block["txids"] or body != tuple(header[6:8]):
            raise ValueError("wrong live block body")
        offset = end
    if offset != len(payments):
        raise ValueError("unused payments")


def live(folder, source, receivers):
    summary = report(folder, extended=True)
    with gzip.open(folder / "payments.cbor.gz") as f:
        batches = cbor2.load(f)
    with (folder / "traffic.csv").open() as f:
        demand = list(csv.DictReader(f))
    if [len(b) for b in batches] != [int(r["transactions"]) for r in demand]:
        raise ValueError("inconsistent demand trace")
    payments = [tx for batch in batches for tx in batch]
    if set(summary["trials"]) != set(ORDER):
        raise ValueError("unexpected trial set")
    for name in ORDER:
        records = load(folder / f"{name}-sites.json.gz")
        check_bodies(records["c"]["blocks"], payments)
        trial = summary["trials"][name]
        if trial["epochs"] != 8 or trial["transactions"] != 17865:
            raise ValueError("short workload")
        for site in SITES:
            r = records[site]
            check_build(source["host"], r)
            if r["duration"] != 2250 or r["epochSlots"] != 4000:
                raise ValueError("unexpected live schedule")
            if r["placement"] != (source if site == "a" else receivers[site])["plan"]:
                raise ValueError("changed processor assignment")
            trial["sites"][site]["host"] = check_observations(
                r["placement"], [r["beforeHost"], r["afterHost"]], report_host_swap=True
            )
    return summary


def save(path, value, create):
    if create:
        write(path, value)
    elif read(path) != value:
        raise ValueError(f"{path} differs from measurements")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cold", type=Path)
    parser.add_argument("--live", type=Path)
    parser.add_argument(
        "--pack", type=Path, nargs=2, metavar=("SITE_EXPORTS", "FIXTURE")
    )
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    result = cold(args.cold)
    save(args.cold / "summary.json", result, args.write)
    chart = args.cold / "paired.svg"
    labels = tuple(
        f"Site A to {site} ({result['links'][role]['rttUs']['median'] / 1000:.1f} ms)"
        for site, role in zip("BC", PATHS, strict=True)
    )
    svg = plot(result["links"], labels)
    if args.write:
        chart.write_text(svg)
    elif chart.read_text() != svg:
        raise ValueError("chart differs from measurements")
    print("Verified cold WAN schedule, signed blocks, endpoints and timings.")
    if args.live:
        if args.pack:
            pack(args.live, *args.pack, extended=True)
        summary = live(
            args.live,
            read(args.cold / "source.json"),
            {"b": read(args.cold / "near.json"), "c": read(args.cold / "far.json")},
        )
        save(args.live / "summary.json", summary, args.write)
        print("Verified live payments, headers, stake and timing reports.")
