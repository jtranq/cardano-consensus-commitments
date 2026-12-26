"""Run matched controls and the fixed-width encoder on epochs 665 through 667."""

import argparse
import csv
from gzip import GzipFile
from io import TextIOWrapper
import os
from pathlib import Path
import platform
import shutil
import time

from archive import audit
from phases import events, intervals
from pilot import (
    REFERENCE,
    ROOT,
    cgroup,
    counters,
    digest,
    verify_smoke,
    window,
    write,
)
from readiness_report import SAMPLE, checks
from replay_mainnet import replay

START = 201916794
PARENT = "69bdf82718df550d6667f680ff7d2df7b02d24b5126146a78ccbe91afbe73e83"
SNAPSHOT = "d5b3c4b1ac30ae2c7f9889e0e693f30673e356ba059170487595620439e08ed9"
FIRST, END = 665, 668
ORDERS = ("ABX", "XBA", "BXA", "AXB", "XAB", "BAX")
LABELS = tuple(f"{i}-{mode}" for i, order in enumerate(ORDERS) for mode in order)
COLUMNS = ["epoch", "slot", "ledgerUs", "hookNs", "beginNs", "endNs", "major", "gcUs"]


def reference():
    with REFERENCE.open() as f:
        return {int(r["epoch"]): r for r in csv.DictReader(f) if FIRST <= int(r["epoch"]) < END}


def collector_events(data):
    # GHC 9.6.7 emits sync markers from both NonMovingMark.c and Stats.c.
    # A budget-limited mark can return without a stop marker inside sync.
    # The outer sync covers all that work. Never infer a missing timestamp.
    depth = 0
    for record in sorted(events(data, replay=True), key=lambda x: x[0]):
        _, phase, _, action = record
        if phase == "sync":
            depth += 1 if action == "begin" else -1
            if not 0 <= depth <= 2:
                raise ValueError("invalid nested collector synchronization")
            if depth != (1 if action == "begin" else 0):
                continue
        elif phase == "mark" and depth:
            continue
        yield record
    if depth:
        raise ValueError("incomplete collector synchronization")


def timeline(path, count):
    blocks, gc = [], []
    for phase, _, start, end in intervals(collector_events(path.read_bytes())):
        if end < start:
            raise ValueError("negative event duration")
        if phase == "ledger":
            blocks.append((start, end))
        else:
            gc.append((phase, start, end))
    if len(blocks) != count or not any(k == "mark" for k, _, _ in gc):
        raise ValueError("missing ledger or concurrent mark events")
    return blocks, sorted(gc, key=lambda x: x[1])


def export(prefix, directory, count):
    spans, collections = timeline(prefix.with_suffix(".eventlog"), count)
    with (directory / f"{prefix.name}-gc.csv").open("w") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(("phase", "beginNs", "endNs"))
        writer.writerows(collections)
    with (
        prefix.with_suffix(".samples").open("rb") as samples,
        prefix.with_suffix(".csv").open() as ledger,
        (directory / f"{prefix.name}.csv.gz").open("wb") as out,
        GzipFile(filename="", mode="wb", fileobj=out, mtime=0) as zipped,
        TextIOWrapper(zipped, encoding="ascii", newline="") as stream,
    ):
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(COLUMNS)
        rows = csv.DictReader(ledger, delimiter="\t")
        for (start, end), row in zip(spans, rows, strict=True):
            slot, epoch, elapsed, *_ = SAMPLE.unpack(samples.read(SAMPLE.size))
            if slot != int(row["slot"]):
                raise ValueError("wrong sample slot")
            writer.writerow(
                (epoch, slot, row["totalTime"], elapsed, start, end, row["majGcCount"], row["gc"])
            )
        if samples.read(1):
            raise ValueError("trailing samples")


def verify(work, prefix, epochs, enabled):
    metrics, summaries = checks(work, prefix, enabled, epochs)
    ref = reference()
    if len(summaries) != END - FIRST:
        raise ValueError("wrong number of epochs")
    for row in summaries:
        expected = ref[row["epoch"]]
        for key in ("blocks", "transactions", "tip", "stakeRoot", "firstSlot", "lastSlot"):
            if str(row[key]) != expected[key]:
                raise ValueError(f"reference mismatch for {key}")
        if enabled and row["sequenceSha256"] != expected["sequenceSha256"]:
            raise ValueError("wrong commitment sequence")
    return dict(process=metrics, epochs=summaries)


def check_environment(sample):
    # On a host without swap devices Docker can still change its swap limit.
    # Reject any swap device or paging, and compare all non-limit counters.
    if (
        sample["before"]["SwapTotal"]
        or sample["after"]["SwapTotal"]
        or sample["host"]["pagingObserved"]
    ):
        raise ValueError("host has swap or observed paging")
    before, after = (sample[key] for key in ("cgroupBefore", "cgroupAfter"))
    if before["swapBytes"] or after["swapBytes"]:
        raise ValueError("nonzero cgroup swap usage")
    for counter in ("throttledUs", "events"):
        if before[counter] != after[counter]:
            raise ValueError("CPU throttling or memory events during replay")


def run(binary, work, out, deadline):
    if platform.system() != "Linux" or not shutil.which("timeout"):
        raise RuntimeError("requires Linux and GNU timeout")
    epochs = audit(work, FIRST, END)
    count = sum(row["blocks"] for row in epochs)
    if (
        count != 64243
        or epochs[0]["ancestor"] != PARENT
        or epochs[-1]["tip"] != reference()[667]["tip"]
    ):
        raise ValueError("wrong mainnet window")
    if counters()["MemAvailable"] < 36 * 2**30:
        raise RuntimeError("insufficient free memory")
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    directory = out / "results"
    directory.mkdir()
    cpu = next(
        s.split(":", 1)[1].strip()
        for s in Path("/proc/cpuinfo").read_text().splitlines()
        if s.startswith("model name")
    )
    info = dict(
        cpu=cpu,
        affinity=sorted(os.sched_getaffinity(0)),
        kernel=platform.release(),
        binarySha256=digest(binary),
        snapshotSha256=SNAPSHOT,
        inputsSha256=digest(ROOT / "readiness/inputs.sha256"),
        referenceSha256=digest(REFERENCE),
        order=LABELS,
        runs={},
        complete=False,
    )
    manifest = directory / "trial.json"
    write(manifest, info)
    pool_hash = None
    for label in ("warmup-original", "warmup-root", *LABELS):
        remaining = int(deadline - time.time())
        if remaining < 60 or shutil.disk_usage(out).free < 2**32:
            raise RuntimeError("time or disk exhausted")
        if digest(binary) != info["binarySha256"]:
            raise ValueError("binary changed")
        warm = label.startswith("warmup")
        enabled = warm or label.endswith("X")
        prefix = out / label
        sample = dict(complete=False, before=counters(), cgroupBefore=cgroup())
        info["runs"][label] = sample
        write(manifest, info)
        try:
            replay(
                binary,
                work,
                prefix,
                enabled,
                128 if warm else count,
                encoder=label != "warmup-original",
                start_slot=START,
                trace=True,
                timeout=remaining,
            )
        finally:
            sample.update(after=counters(), cgroupAfter=cgroup())
            sample["host"] = window(sample["before"], sample["after"])
            write(manifest, info)
        check_environment(sample)
        if label == "warmup-root":
            verify_smoke(out, 128)
        if not warm:
            sample.update(verify(work, prefix, epochs, enabled))
            pools = digest(prefix.with_suffix(".pools"))
            if pool_hash is not None and pools != pool_hash:
                raise ValueError("stake inputs changed")
            pool_hash = pools
            sample["poolSha256"] = pools
            export(prefix, directory, count)
        sample["rawSha256"] = {p.suffix: digest(p) for p in out.glob(label + ".*")}
        sample["complete"] = True
        write(manifest, info)
        print("Verified", label, flush=True)
    info["complete"] = True
    write(manifest, info)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("work", type=Path)
    cli.add_argument("--prepare", action="store_true")
    cli.add_argument("--binary", type=Path)
    cli.add_argument("--out", type=Path)
    cli.add_argument("--deadline", type=int, help="absolute Unix time to stop validation")
    args = cli.parse_args()
    if args.prepare:
        from fixtures import prepare

        prepare(
            args.work, 6, first=FIRST, end=END, point=f"{START}.{PARENT}", snapshot_hash=SNAPSHOT
        )
    elif args.binary and args.out and args.deadline:
        run(args.binary.resolve(), args.work.resolve(), args.out.resolve(), args.deadline)
    else:
        cli.error("specify --prepare or --binary, --out and --deadline")
