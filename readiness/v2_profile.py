"""Repeat the archive scan and profile successful Python proof checks on Linux."""

import argparse
from array import array
from concurrent.futures import ProcessPoolExecutor, as_completed
from hashlib import sha256
import json
from pathlib import Path
import sys
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

import v2_blocks as scanner


def digest(row):
    return sha256(json.dumps(row, separators=(",", ":"), sort_keys=True).encode()).hexdigest()


def timed(fn, samples):
    def call(*args):
        t0 = perf_counter_ns()
        value = fn(*args)
        # Exceptions from deliberate mutations pass through without entering the sample.
        samples.append(perf_counter_ns() - t0)
        return value
    return call


def describe(samples, expected):
    scanner.require(len(samples) == expected, "incomplete positive timing series")
    if not samples:
        return None
    data = sorted(samples)
    return dict(count=len(data), totalNs=sum(data), medianNs=data[(len(data) - 1) // 2],
                p99Ns=data[(99 * len(data) - 1) // 100])


def measure(e, params):
    from resource import getrusage, RUSAGE_SELF

    start, cpu = perf_counter_ns(), process_time_ns()
    ref, independent = array("Q"), array("Q")
    with patch.object(scanner, "verify_tx", timed(scanner.verify_tx, ref)), \
            patch.object(scanner.other, "verify_tx", timed(scanner.other.verify_tx, independent)):
        row = scanner.scan(e, params, None)
    wall, used = perf_counter_ns() - start, process_time_ns() - cpu
    rss = getrusage(RUSAGE_SELF).ru_maxrss
    count = row["transactions"] if e >= scanner.FIRST else 0
    events = row.pop("registrations")
    row["registrationSha256"] = sha256(json.dumps(events, separators=(",", ":")).encode()).hexdigest()
    return dict(epoch=e, receiptSha256=digest(row), wallNs=wall, cpuNs=used, workerPeakKiB=rss,
                reference=describe(ref, count), independent=describe(independent, count))


def repeat(inputs, jobs):
    scanner.require(sys.platform == "linux", "Linux ru_maxrss in KiB required")
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        # Start the largest archive first to avoid an idle pool late in the run.
        order = sorted(inputs, key=lambda e: (e != 660, e))
        futures = [pool.submit(measure, e, inputs[e]) for e in order]
        for future in as_completed(futures):
            yield future.result()


def verify(rows, samples):
    scanner.require([r["epoch"] for r in samples] == list(range(scanner.FIRST - 2, scanner.END)),
                    "missing profile epoch")
    for row, sample in zip(rows, samples, strict=True):
        scanner.require(row["epoch"] == sample["epoch"] and digest(row) == sample["receiptSha256"],
                        "profile input or result changed")
        scanner.require(min(sample[k] for k in ("workerPeakKiB", "wallNs", "cpuNs")) > 0,
                        "invalid resource measurement")
        for key in ("reference", "independent"):
            timing = sample[key]
            if row["epoch"] < scanner.FIRST:
                scanner.require(timing is None, "timed warm-up")
            else:
                scanner.require(timing["count"] == row["transactions"]
                                and 0 < timing["medianNs"] <= timing["p99Ns"] <= timing["totalNs"],
                                "invalid verifier timing")


if __name__ == "__main__":
    from v2_receipts import DATA, history, settings

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("--jobs", type=int, default=12)
    args = cli.parse_args()
    samples = sorted(repeat(settings(*history()), args.jobs), key=lambda r: r["epoch"])
    verify(json.loads((DATA / "blocks.json").read_bytes()), samples)
    with args.output.open("x") as stream:
        json.dump(samples, stream, indent=2)
        stream.write("\n")
