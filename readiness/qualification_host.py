"""Sample a dedicated Linux CPU partition and recheck the retained observations."""

import argparse
import json
import os
from pathlib import Path
import platform
import time

GROUP = Path("/sys/fs/cgroup/commitment-bench")
CPU = Path("/sys/devices/system/cpu")
GIB = 2**30
MAX_GAP = 5 * 10**9


def cpulist(text):
    result = set()
    for item in text.strip().split(","):
        lo, _, hi = item.partition("-")
        result.update(range(int(lo), int(hi or lo) + 1))
    return sorted(result)


def siblings(cpu):
    return cpulist((CPU / f"cpu{cpu}/topology/thread_siblings_list").read_text())


def topology(cpus):
    pairs = [siblings(c) for c in cpus]
    if len(cpus) != 2 or set.intersection(*map(set, pairs)):
        raise ValueError("select two distinct cores")
    return pairs


def configuration(cpus):
    if platform.system() != "Linux":
        raise RuntimeError("requires Linux and a dedicated cgroup v2 partition")
    policy = []
    for c in cpus:
        path = CPU / f"cpu{c}/cpufreq/scaling_governor"
        policy.append(path.read_text().strip() if path.exists() else None)

    def field(name):
        return (GROUP / name).read_text().strip()

    return dict(
        system=platform.system(),
        kernel=platform.release(),
        arch=platform.machine(),
        cpu=next(
            (
                s.split(":", 1)[1].strip()
                for s in Path("/proc/cpuinfo").read_text().splitlines()
                if s.startswith("model name")
            ),
            platform.machine(),
        ),
        cpus=cpus,
        siblings=topology(cpus),
        governors=policy,
        partition=field("cpuset.cpus.partition"),
        effective=cpulist(field("cpuset.cpus.effective")),
        cpuMax=field("cpu.max"),
        memoryMax=field("memory.max"),
        swapMax=field("memory.swap.max"),
        ticksPerSecond=os.sysconf("SC_CLK_TCK"),
    )


def pressure(path, kind):
    line = next(
        line for line in path.read_text().splitlines() if line.startswith(kind + " ")
    )
    return int(line.split("total=")[1])


def sample(cpus):
    def values(path):
        return {
            k: int(v)
            for k, v in (line.split() for line in path.read_text().splitlines())
        }

    mem = {
        row.split(":")[0]: int(row.split()[1]) * 1024
        for row in Path("/proc/meminfo").read_text().splitlines()
        if row.startswith(("MemAvailable:", "MemTotal:", "SwapTotal:"))
    }
    pages = values(Path("/proc/vmstat"))
    stats = values(GROUP / "cpu.stat")
    lines = {
        r[0]: list(map(int, r[1:9]))
        for r in (s.split() for s in Path("/proc/stat").read_text().splitlines())
        if r[0].startswith("cpu")
    }
    cpu = [lines[f"cpu{c}"] for c in cpus]
    return dict(
        ns=time.monotonic_ns(),
        config=configuration(cpus),
        swapDevices=len(Path("/proc/swaps").read_text().splitlines()) - 1,
        swapUsed=int((GROUP / "memory.swap.current").read_text()),
        swapIn=pages["pswpin"],
        swapOut=pages["pswpout"],
        cpuTicks=sum(map(sum, cpu)),
        stealTicks=sum(r[7] for r in cpu),
        throttled=stats["nr_throttled"],
        throttledUs=stats["throttled_usec"],
        memoryEvents=values(GROUP / "memory.events"),
        memoryPressureUs=pressure(GROUP / "memory.pressure", "some"),
        cpuPressureUs=pressure(GROUP / "cpu.pressure", "some"),
        **mem,
    )


def valid_config(config):
    cpus = config["cpus"]
    a, b = config["siblings"]
    if (
        config["system"] != "Linux"
        or len(cpus) != 2
        or cpus[0] not in a
        or cpus[1] not in b
        or set(a).intersection(b)
        or sorted(a + b) != config["effective"]
        or config["partition"] != "isolated"
        or config["swapMax"] != "0"
        or config["cpuMax"].split()[0] != "max"
        or config["memoryMax"] != "max"
        or config["ticksPerSecond"] <= 0
    ):
        raise ValueError(
            "CPU partition, memory limit or swap policy does not match the protocol"
        )


def verify(samples, *, continuous=False, replay=False):
    if not samples:
        raise ValueError("missing host observations")
    first, last = samples[0], samples[-1]
    valid_config(first["config"])
    if replay and first["MemAvailable"] < 40 * GIB:
        raise ValueError("historical replay needs at least 40 GiB available")
    previous = None
    fixed = (
        "config",
        "MemTotal",
        "swapIn",
        "swapOut",
        "throttled",
        "throttledUs",
        "memoryEvents",
        "memoryPressureUs",
    )
    monotonic = ("cpuTicks", "stealTicks", "cpuPressureUs")
    for s in samples:
        if any(s[k] for k in ("SwapTotal", "swapDevices", "swapUsed")):
            raise ValueError("swap must be disabled throughout")
        if s["MemAvailable"] < 4 * GIB or s["MemAvailable"] > s["MemTotal"]:
            raise ValueError("insufficient memory headroom")
        for k in fixed:
            if s[k] != first[k]:
                raise ValueError("changed host counter or placement: " + k)
        if previous:
            gap = s["ns"] - previous["ns"]
            if gap <= 0 or (continuous and gap > MAX_GAP):
                raise ValueError("missing or out-of-order host samples")
            if any(s[k] < previous[k] for k in monotonic):
                raise ValueError("host counters went backwards")
        previous = s
    ticks = last["cpuTicks"] - first["cpuTicks"]
    stolen = last["stealTicks"] - first["stealTicks"]
    if continuous and (ticks <= 0 or 1000 * stolen >= ticks):
        raise ValueError("CPU steal reached the 0.1% limit")
    return dict(
        observations=len(samples),
        minimumAvailableBytes=min(s["MemAvailable"] for s in samples),
        cpuPressureUs=last["cpuPressureUs"] - first["cpuPressureUs"],
        cpuTicks=ticks,
        stealTicks=stolen,
    )


def boundary():
    if "0::/" + GROUP.name not in Path("/proc/self/cgroup").read_text().splitlines():
        raise RuntimeError("benchmark outside the reserved partition")
    return sample(sorted(os.sched_getaffinity(0)))


def check_coverage(monitor, runs, replay):
    if not runs or len(monitor) < 2:
        raise ValueError("incomplete monitoring")
    points = []
    for start, end in runs:
        if start["ns"] >= end["ns"] or points and start["ns"] <= points[-1]["ns"]:
            raise ValueError("overlapping runs")
        points.extend([start, end])
    if monitor[0]["ns"] > points[0]["ns"] or monitor[-1]["ns"] < points[-1]["ns"]:
        raise ValueError("monitor does not cover every run")
    # Concurrent reads can straddle a scheduler tick. Check each stream
    # in acquisition order and use the monitor for the outer time bounds.
    verify(points, replay=replay)
    verify([monitor[0], *points, monitor[-1]])
    observed = verify(monitor, continuous=True)
    observed["minimumAvailableBytes"] = min(
        observed["minimumAvailableBytes"], min(s["MemAvailable"] for s in points)
    )
    return observed


def watch(folder, cpus, observe=None):
    if set(os.sched_getaffinity(0)).intersection(set().union(*topology(cpus))):
        raise RuntimeError("monitor must run outside the reserved cores")
    with (folder / "monitor.jsonl").open("x") as out:
        first = sample(cpus)
        current = previous = first
        while True:
            print(json.dumps(current, separators=(",", ":")), file=out, flush=True)
            verify([first] if first is current else [first, current])
            if current is not first and current["ns"] - previous["ns"] > MAX_GAP:
                raise ValueError("sampling interrupted")
            previous = current
            if observe is not None:
                observe()
            if (folder / "done").exists():
                # The stop marker can appear while a sample is being collected.
                print(
                    json.dumps(sample(cpus), separators=(",", ":")),
                    file=out,
                    flush=True,
                )
                return
            time.sleep(1)
            current = sample(cpus)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cores", type=cpulist)
    cli.add_argument("--watch", type=Path)
    cli.add_argument("--memory", action="store_true")
    cli.add_argument("--probe", type=Path)
    cli.add_argument("--check-probe", type=Path)
    cli.add_argument("--workload", choices=("relay", "replay"))
    args = cli.parse_args()
    if args.probe:
        before = boundary()
        verify([before], replay=args.workload == "replay")
        # Cross multiple monitor periods and check that the launcher placed
        # this process correctly before starting an expensive build.
        end = time.monotonic() + 2.5
        while time.monotonic() < end:
            sum(range(10000))
        (args.probe / "probe.json").write_text(json.dumps([before, boundary()]))
    elif args.check_probe:
        path = args.check_probe
        bounds = json.loads((path / "probe.json").read_text())
        records = [
            json.loads(line)
            for line in (path / "monitor.jsonl").read_text().splitlines()
        ]
        print(
            json.dumps(
                check_coverage(records, [bounds], args.workload == "replay"), indent=2
            )
        )
    elif args.watch and args.memory:
        from memory_samples import observer

        with (args.watch / "process.jsonl").open("x") as out:
            watch(args.watch, args.cores, observer(args.watch, GROUP, out))
    elif args.watch:
        watch(args.watch, args.cores)
    else:
        print(",".join(str(c) for c in sorted(set().union(*topology(args.cores)))))
