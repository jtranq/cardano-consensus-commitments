"""Measure how much two identical upstream ChainDB processes can differ."""

from pathlib import Path
import resource
import shutil
from statistics import median
import subprocess
from tempfile import TemporaryDirectory

from allocation import build_info
from fork_compare import candidates
from fork_runner import once, schedule
from linux_trial import digest
from long_sync import encode, read_cbor
from pilot_timings import upper_median
from qualification_host import boundary, verify
from readiness_report import percentile
from relay_fixture import BLOCKS, MEASURED, WARMUP, inspect
from testnet import write

PAIRS = 8
LENGTHS = (130, 1000, 5000, MEASURED)
MS = 1_000_000


def check_plan(plan):
    tools = plan["toolchain"]
    packages = plan["packages"]
    components = {
        unit
        for name, version, unit, _, _ in packages
        if (name, version) == ("ouroboros-consensus", "5.5.0.0")
    }
    if (
        tools["os"] != "linux"
        or tools["compiler-id"] != "ghc-9.6.7"
        or tools["cabal-version"] != "3.12.1.0"
        or not {"lib", "exe:db-synthesizer"} <= components
        or any(
            row[0] == "cardano-commitment-poc" or "commitment-bench" in row[3]
            for row in packages
        )
    ):
        raise ValueError("expected upstream Linux relay plan")


def measure(binary, source, work):
    # The only child between these resource readings is the metered process.
    start = resource.getrusage(resource.RUSAGE_CHILDREN)
    before = boundary()
    verify([before])
    raw = once(binary, source, work, require_phases=False, child_rss=True)
    after = boundary()
    end = resource.getrusage(resource.RUSAGE_CHILDREN)
    raw.update(
        before=before,
        after=after,
        involuntarySwitches=end.ru_nivcsw - start.ru_nivcsw,
        voluntarySwitches=end.ru_nvcsw - start.ru_nvcsw,
    )
    return raw


def virtualization():
    virt = subprocess.run(["systemd-detect-virt"], capture_output=True, text=True)
    if virt.returncode not in (0, 1) or not virt.stdout.strip():
        raise ValueError("could not record virtualization status")
    return virt.stdout.strip()


def run(folder, upstream, fixture):
    binary = upstream / "relay-meter"
    plan = build_info(upstream / "dist-newstyle/cache/plan.json")
    check_plan(plan)
    encode(folder / "plans.cbor.gz", plan)
    exe = digest(binary)
    shutil.copyfile(fixture / "chain.cbor.gz", folder / "chain.cbor.gz")
    with TemporaryDirectory(dir=folder) as tmp:
        source = Path(tmp) / "chain"
        key = inspect(folder, source)
        trial = dict(
            workload="calibration",
            rssSource="gnu-time",
            binaries=dict(stock=exe),
            schedule=key,
            virtualization=virtualization(),
        )
        write(folder / "trial.json", trial)
        for index in range(2 * PAIRS):
            if digest(binary) != exe or schedule(source) != key:
                raise ValueError("changed input before measurement")
            with TemporaryDirectory(dir=tmp) as work:
                record = measure(binary, source, Path(work))
            record.update(index=index, executable=exe, schedule=key)
            encode(folder / f"run-{index:02}.cbor.gz", record)
            verify([record["before"], record["after"]])
            summarize(record, index, exe, key, child_rss=True)
            print("Verified process", index + 1, "of", 2 * PAIRS, flush=True)
        if digest(binary) != exe or schedule(source) != key:
            raise ValueError("changed input after measurement")


def timings(rows):
    if len(rows) != BLOCKS:
        raise ValueError("incomplete calibration trace")
    sample = rows[WARMUP:]
    times = [r["wholeNs"] for r in sample]
    ranked = sorted(sample, key=lambda r: r["wholeNs"], reverse=True)
    # For exactly 10,000 timings the p99 is the 101st slowest.
    tail = ranked[MEASURED // 100]
    return dict(
        p99Ns={str(n): percentile(times[:n], 0.99) for n in LENGTHS},
        fullP99Ns=percentile([r["wholeNs"] for r in rows], 0.99),
        medianNs=median(times),
        maximumNs=max(times),
        p99Slot=tail["slot"],
        p99GcNs=tail["gcNs"],
        top100WithGc=sum(r["gcNs"] > 0 for r in ranked[:100]),
        validationGcNs=sum(r["gcNs"] for r in sample),
        validationNs=sum(times),
        threadBytes=sum(r["threadBytes"] for r in sample),
    )


def summarize(raw, index, exe, key, *, child_rss=False):
    a, b = raw["before"], raw["after"]
    elapsed = raw["elapsedNs"]
    if (
        (raw["index"], raw["executable"], raw["schedule"]) != (index, exe, key)
        or not 0 < elapsed <= b["ns"] - a["ns"]
        or (child_rss != ("childPeakKiB" in raw))
        or (child_rss and not 0 < raw["childPeakKiB"] * 1024 <= raw["peakRssBytes"])
        or raw["phases"]
        or len(raw["marks"]) != BLOCKS * 6
        or not 0 <= raw["marks"][0][0] <= raw["marks"][-1][0] <= elapsed
        or any(not 0 <= start <= end <= elapsed for start, end in raw["gc"])
        or min(raw[k] for k in ("allocatedBytes", "residencyBytes", "peakRssBytes"))
        <= 0
        or min(raw["involuntarySwitches"], raw["voluntarySwitches"]) < 0
    ):
        raise ValueError("invalid process, driver or schedule")
    points = [(i, i, "extend") for i in range(BLOCKS)]
    rows = list(candidates(raw, False, points, marked=False))
    return dict(
        **timings(rows),
        elapsedNs=elapsed,
        peakRssBytes=raw["childPeakKiB"] * 1024 if child_rss else None,
        outerWait4Bytes=raw["peakRssBytes"],
        allocatedBytes=raw["allocatedBytes"],
        cpuSeconds=raw["cpuSeconds"],
        gcNs=sum(end - start for start, end in raw["gc"]),
        cpuPressureUs=b["cpuPressureUs"] - a["cpuPressureUs"],
        involuntarySwitches=raw["involuntarySwitches"],
        voluntarySwitches=raw["voluntarySwitches"],
    )


def differences(values, limit):
    absolute = list(map(abs, values))
    return dict(
        differences=values,
        signedMedian=median(values),
        absoluteMedian=median(absolute),
        maximumAbsolute=max(absolute),
        misses=sum(v >= limit for v in absolute),
        limit=limit,
        **upper_median(absolute),
    )


def compare(runs):
    if len(runs) != 2 * PAIRS:
        raise ValueError("incomplete calibration")
    groups = list(zip(runs[::2], runs[1::2], strict=True))
    windows = {}
    for length in LENGTHS:
        k = str(length)
        windows[k] = differences([b["p99Ns"][k] - a["p99Ns"][k] for a, b in groups], MS)
    peak = passed = None
    # The first archived trial has only the contaminated outer counter.
    if any(r["peakRssBytes"] is not None for r in runs):
        if not all(r["peakRssBytes"] for r in runs):
            raise ValueError("missing child RSS")
        rss = []
        for a, b in groups:
            x, y = a["peakRssBytes"], b["peakRssBytes"]
            rss.append(100 * (y - x) / min(x, y))
        peak = differences(rss, 2)
        passed = windows[str(MEASURED)]["upper"] < MS and peak["upper"] < 2
    return dict(
        latencyNs=windows,
        fullLatencyNs=differences(
            [b["fullP99Ns"] - a["fullP99Ns"] for a, b in groups], MS
        ),
        peakRssPct=peak,
        withinBounds=passed,
    )


def report(folder, windows, trial):
    check_plan(read_cbor(folder, "plans"))
    source = trial.get("rssSource", "wait4")
    if source not in ("wait4", "gnu-time"):
        raise ValueError("unknown memory source")
    key = inspect(folder)
    if trial["schedule"] != key or not trial["virtualization"]:
        raise ValueError("unexpected calibration input")
    exe = trial["binaries"]["stock"]
    runs = []
    for i in range(2 * PAIRS):
        raw = read_cbor(folder, f"run-{i:02}")
        runs.append(summarize(raw, i, exe, key, child_rss=source == "gnu-time"))
        windows.append((raw["before"], raw["after"]))
    return dict(processes=runs, comparisons=compare(runs))
