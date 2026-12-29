"""Compare optimized relay validation with matched and repeated controls."""

from pathlib import Path
import shutil
from statistics import median
from tempfile import TemporaryDirectory

from fork_runner import schedule
from linux_trial import digest
from long_sync import encode, read_cbor
from pilot_timings import upper_median
from qualification_host import verify
from relay_calibration import (
    MS,
    check_plan,
    compare,
    measure,
    summarize,
    virtualization,
)
from relay_fixture import MEASURED
from relay_pair import inspect
from relay_replay import BUILD, MODE, design
from relay_report import PAIRS
from testnet import read, write

ORDERS = (*design(0), *design(1))
ARMS = tuple(arm for order in ORDERS for arm in order)


def run(folder, binaries, fixture):
    check_plan(read_cbor(folder, "plans")["stock"])
    shutil.copyfile(fixture / "pair.cbor.gz", folder / "pair.cbor.gz")
    with TemporaryDirectory(dir=folder) as tmp:
        source = Path(tmp) / "chains"
        keys = inspect(folder, source)
        trial = read(folder / "trial.json")
        trial.update(
            rssSource="gnu-time", schedules=keys, virtualization=virtualization()
        )
        write(folder / "trial.json", trial)
        for index, arm in enumerate(ARMS):
            mode = MODE[arm]
            binary = binaries[BUILD[arm]]
            exe = trial["binaries"][BUILD[arm]]
            chain = source / mode
            if digest(binary) != exe or schedule(chain) != keys[mode]:
                raise ValueError("changed executable or input before measurement")
            with TemporaryDirectory(dir=tmp) as work:
                record = measure(binary, chain, Path(work))
            record.update(label=arm, index=index, executable=exe, schedule=keys[mode])
            encode(folder / f"run-{index:02}.cbor.gz", record)
            verify([record["before"], record["after"]])
            process(record, index, trial)
            if schedule(chain) != keys[mode]:
                raise ValueError("changed signed blocks after measurement")
            print("Verified process", index + 1, "of", len(ARMS), arm, flush=True)


def process(record, index, trial):
    arm = ARMS[index]
    if record["label"] != arm:
        raise ValueError("unexpected arm order")
    exe = trial["binaries"][BUILD[arm]]
    key = trial["schedules"][MODE[arm]]
    return summarize(record, index, exe, key, child_rss=True)


def effect(values, limit):
    return dict(
        differences=values,
        median=median(values),
        maximum=max(values),
        misses=sum(value >= limit for value in values),
        limit=limit,
        **upper_median(values),
    )


def comparisons(rounds):
    if len(rounds) != len(ORDERS) or any(set(r) != set(BUILD) for r in rounds):
        raise ValueError("incomplete comparison")
    result = {}
    window = str(MEASURED)
    for first, second in PAIRS:
        pairs = [(r[first], r[second]) for r in rounds]
        result[first + "Vs" + second.title()] = dict(
            latencyNs=effect(
                [a["p99Ns"][window] - b["p99Ns"][window] for a, b in pairs], MS
            ),
            fullLatencyNs=effect(
                [a["fullP99Ns"] - b["fullP99Ns"] for a, b in pairs], MS
            ),
            peakRssPct=effect(
                [
                    100 * (a["peakRssBytes"] - b["peakRssBytes"]) / b["peakRssBytes"]
                    for a, b in pairs
                ],
                2,
            ),
        )
    # Absolute repeatability uses the smaller RSS as denominator in either direction.
    controls = compare([r[k] for r in rounds for k in ("upstream", "repeat")])
    return dict(rounds=rounds, comparisons=result, repeatability=controls)


def report(folder, windows, trial):
    check_plan(read_cbor(folder, "plans")["stock"])
    if (
        trial["rssSource"] != "gnu-time"
        or not trial["virtualization"]
        or trial["schedules"] != inspect(folder)
    ):
        raise ValueError("unexpected comparison metadata")
    expected = [f"run-{i:02}.cbor.gz" for i in range(len(ARMS))]
    if sorted(p.name for p in folder.glob("run-*.cbor.gz")) != expected:
        raise ValueError("missing or extra relay process")
    rounds = []
    for order in ORDERS:
        group = {}
        for arm in order:
            index = len(windows)
            record = read_cbor(folder, f"run-{index:02}")
            group[arm] = process(record, index, trial)
            windows.append((record["before"], record["after"]))
        rounds.append(group)
    return comparisons(rounds)
