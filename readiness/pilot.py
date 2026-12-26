"""Run a time-limited Linux pilot with matched inputs, diagnostics and binary."""

import argparse
import csv
from datetime import datetime, timezone
from hashlib import file_digest
import json
from pathlib import Path
import platform
import os
import shutil
import time

from archive import FIRST, END, audit
from readiness_report import SAMPLE, process, report
from replay_mainnet import FINAL, INITIAL, replay

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "results/readiness/0-on.csv"
ORDER = ("0-off", "0-on", "1-on", "1-off")
# Draw four of eight pair indices once, before observing any timings.
ENCODER_ORDER = tuple(
    f"{i}-{mode}"
    for i in range(8)
    for mode in (("on", "off") if i in (2, 4, 5, 6) else ("off", "on"))
)
PROCS = Path("/proc")


def cgroup(root=Path("/sys/fs/cgroup"), *, track_paging=False):
    def values(name):
        return dict(line.split() for line in (root / name).read_text().splitlines())

    stats = values("memory.stat") if track_paging else {}
    return {
        **({k: int(stats[k]) for k in ("pswpin", "pswpout")} if track_paging else {}),
        "swapMax": (root / "memory.swap.max").read_text().strip(),
        "swapBytes": int((root / "memory.swap.current").read_text()),
        "throttledUs": int(values("cpu.stat")["throttled_usec"]),
        "events": {k: int(v) for k, v in values("memory.events").items()},
    }


def check_cgroup(before, after, *, track_paging=False):
    if track_paging:
        # These kernel counters accumulate across the full interval. A zero
        # reading of memory.swap.current alone could miss a transient swap.
        for key in ("pswpin", "pswpout"):
            if before[key] != after[key]:
                raise ValueError("swap activity in the replay cgroup")
        if before["swapBytes"] or after["swapBytes"]:
            raise ValueError("nonzero cgroup swap usage")
        before = {k: v for k, v in before.items() if k != "swapMax"}
        after = {k: v for k, v in after.items() if k != "swapMax"}
    else:
        for sample in (before, after):
            if sample["swapMax"] != "0" or sample["swapBytes"] != 0:
                raise ValueError("the replay cgroup must have swap disabled")
    if before != after:
        raise ValueError("CPU throttling or memory pressure in the replay cgroup")


def digest(path):
    with path.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


def counters(proc=PROCS):
    vm = dict(line.split() for line in (proc / "vmstat").read_text().splitlines())
    cpu = list(map(int, (proc / "stat").read_text().splitlines()[0].split()[1:9]))
    memory = {
        s.split(":")[0]: int(s.split()[1]) * 1024
        for s in (proc / "meminfo").read_text().splitlines()
        if s.startswith(("MemAvailable:", "MemTotal:", "SwapTotal:", "SwapFree:"))
    }
    return dict(
        timeUtc=datetime.now(timezone.utc).isoformat(),
        cpuTicks=sum(cpu),
        stealTicks=cpu[7],
        swapInPages=int(vm["pswpin"]),
        swapOutPages=int(vm["pswpout"]),
        majorFaults=int(vm["pgmajfault"]),
        **memory,
    )


def window(before, after):
    fields = ("cpuTicks", "stealTicks", "swapInPages", "swapOutPages", "majorFaults")
    change = {k: after[k] - before[k] for k in fields}
    if min(change.values()) < 0 or not change["cpuTicks"]:
        raise ValueError("invalid Linux counter interval")
    return dict(
        stealPercent=100 * change["stealTicks"] / change["cpuTicks"],
        pagingObserved=bool(change["swapInPages"] or change["swapOutPages"]),
        **change,
    )


def write(path, data):
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(path)


def verify_smoke(directory, count):
    def roots(mode):
        p = directory / f"warmup-{mode}.samples"
        if p.stat().st_size != count * SAMPLE.size:
            raise ValueError("wrong warmup sample count")
        return [
            (s, e, tx, stake, root)
            for s, e, _, tx, stake, root in SAMPLE.iter_unpack(p.read_bytes())
        ]

    if roots("original") != roots("root") or digest(
        directory / "warmup-original.pools"
    ) != digest(directory / "warmup-root.pools"):
        raise ValueError("optimized warmup disagrees with original")


def compare_reference(output, reference=REFERENCE, rounds=2):
    def rows(path):
        with path.open() as f:
            return [
                tuple(
                    row[k]
                    for k in (
                        "epoch",
                        "firstSlot",
                        "lastSlot",
                        "blocks",
                        "transactions",
                        "tip",
                        "stakeRoot",
                        "sequenceSha256",
                    )
                )
                for row in csv.DictReader(f)
            ]

    expected = rows(reference)
    if len(expected) != END - FIRST or any(
        rows(output / f"{i}-on.csv") != expected for i in range(rounds)
    ):
        raise ValueError("optimized replay disagrees with the published epoch commitments")


def run(binary, work, directory, deadline, *, encoder=False, track_paging=False):
    if track_paging and not encoder:
        raise ValueError("cgroup paging counters require the encoder experiment")
    order = ENCODER_ORDER if encoder else ORDER
    rounds = len(order) // 2
    if platform.system() != "Linux" or not shutil.which("timeout"):
        raise RuntimeError("use Linux with GNU timeout")
    if deadline <= time.time():
        raise TimeoutError("deadline passed")
    epochs = audit(work, FIRST, END)
    count = sum(x["blocks"] for x in epochs)
    if (epochs[0]["ancestor"], epochs[-1]["tip"], count) != (INITIAL, FINAL, 638103):
        raise ValueError("unexpected ledger window")
    if counters()["MemAvailable"] < 40 * 2**30:
        raise RuntimeError("insufficient free memory for the dedicated 64 GiB trial")
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    results = directory / "results"
    results.mkdir()
    cpu = next(
        (
            s.split(":", 1)[1].strip()
            for s in (PROCS / "cpuinfo").read_text().splitlines()
            if s.startswith("model name")
        ),
        platform.machine(),
    )
    metadata = dict(
        binarySha256=digest(binary),
        referenceSha256=digest(REFERENCE),
        inputsSha256=digest(ROOT / "readiness/inputs.sha256"),
        cpu=cpu,
        availableCpus=len(os.sched_getaffinity(0)),
        pageBytes=os.sysconf("SC_PAGE_SIZE"),
        kernel=platform.release(),
        architecture=platform.machine(),
        deadlineUtc=datetime.fromtimestamp(deadline, timezone.utc).isoformat(),
        order=order,
        encoder=encoder,
        trackPaging=track_paging,
        affinity=sorted(os.sched_getaffinity(0)),
        samples={},
        verified=False,
    )
    manifest = results / "pilot.json"
    write(manifest, metadata)
    for label in ("warmup-original", "warmup-root", *order):
        seconds = int(deadline - time.time())
        if seconds < 60 or shutil.disk_usage(directory).free < 3 * 2**30:
            raise RuntimeError("time or disk budget exhausted")
        if digest(binary) != metadata["binarySha256"]:
            raise ValueError("binary changed")
        warmup = label.startswith("warmup")
        sample = dict(before=counters(), complete=False)
        if encoder:
            group = cgroup(track_paging=track_paging)
            check_cgroup(group, group, track_paging=track_paging)
            sample["cgroupBefore"] = group
        metadata["samples"][label] = sample
        write(manifest, metadata)
        try:
            replay(
                binary,
                work,
                directory / label,
                not label.endswith("-off"),
                128 if warmup else count,
                root_only=label != "warmup-original",
                encoder=encoder and label != "warmup-original",
                timeout=seconds,
            )
            sample["complete"] = True
        finally:
            if encoder:
                sample["cgroupAfter"] = cgroup(track_paging=track_paging)
            sample["after"] = counters()
            sample["host"] = window(sample["before"], sample["after"])
            write(manifest, metadata)
        if not warmup:
            sample["process"] = process(directory / f"{label}.log")
            write(manifest, metadata)
        if label == "warmup-root":
            verify_smoke(directory, 128)
        if encoder:
            check_cgroup(sample["cgroupBefore"], sample["cgroupAfter"], track_paging=track_paging)
        elif not warmup and sample["host"]["pagingObserved"]:
            raise RuntimeError("swap activity during measured replay, retain diagnostics")
    report(work, directory, results, rounds)
    compare_reference(results, rounds=rounds)
    metadata["verified"] = True
    write(manifest, metadata)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ("binary", "work", "output"):
        cli.add_argument(arg, type=Path)
    cli.add_argument(
        "--deadline", required=True, type=int, help="absolute Unix time to stop ledger work"
    )
    cli.add_argument(
        "--encoder", action="store_true", help="run the eight-pair fixed-width encoder trial"
    )
    cli.add_argument(
        "--track-paging",
        action="store_true",
        help="check cumulative paging on hosts with a variable swap limit",
    )
    args = cli.parse_args()
    run(
        args.binary.resolve(),
        args.work.resolve(),
        args.output.resolve(),
        args.deadline,
        encoder=args.encoder,
        track_paging=args.track_paging,
    )
