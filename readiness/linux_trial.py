"""Run the four private networks on Linux with cgroup v2 swap disabled."""

import argparse
from datetime import datetime, timezone
from hashlib import file_digest
import os
from pathlib import Path
import platform

import testnet
from audit_network import audit
from catchup import run as catchup
from cluster import write

CGROUP = Path("/sys/fs/cgroup")
BLOCKS = 1024
REPEATS = 4


def counters():
    vm = dict(line.split() for line in Path("/proc/vmstat").read_text().splitlines())
    cpu = dict(line.split() for line in (CGROUP / "cpu.stat").read_text().splitlines())
    swap = int((CGROUP / "memory.swap.current").read_text())
    limit = (CGROUP / "memory.swap.max").read_text().strip()
    if swap or limit != "0":
        raise ValueError("trial requires a cgroup with swap disabled")
    return dict(
        utc=datetime.now(timezone.utc).isoformat(),
        swapBytes=swap,
        swapLimit=limit,
        pswpin=int(vm["pswpin"]),
        pswpout=int(vm["pswpout"]),
        nrThrottled=int(cpu["nr_throttled"]),
        throttledUs=int(cpu["throttled_usec"]),
    )


def digest(path):
    with path.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


def run(binary, cli, fixture, output, work, trace):
    records = []
    cpu = next(s for s in Path("/proc/cpuinfo").read_text().splitlines() if s.startswith("model name"))
    environment = dict(
        cpu=cpu.split(":", 1)[1].strip(),
        kernel=platform.release(),
        python=platform.python_version(),
        cpuLimit=(CGROUP / "cpu.max").read_text().strip(),
        cpuAffinity=sorted(os.sched_getaffinity(0)),
        memoryLimit=(CGROUP / "memory.max").read_text().strip(),
        nodeSha256=digest(binary),
        cliSha256=digest(cli),
        trace=trace,
        observations=records,
    )

    def observe(i, mode, stage):
        records.append(dict(trial=i, mode=mode, stage=stage, **counters()))
        write(output / "environment.json", environment)

    testnet.run(
        binary, cli, fixture, output, work, BLOCKS, 2, isolate=True, trace=trace, observe=observe
    )
    audit(work, output, 2, isolate=True)
    if not trace:
        # Shutdown can leave a different number of trailing empty blocks.
        # Synchronize exactly the measured prefix of every audited source.
        observe(None, "catchup", "before")
        catchup(binary, cli, work, output, 2, REPEATS, count=BLOCKS + 2)
        observe(None, "catchup", "after")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("binary", "cli", "fixture", "output", "work"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--trace", action="store_true")
    args = parser.parse_args()
    run(
        args.binary.resolve(),
        args.cli.resolve(),
        args.fixture,
        args.output,
        args.work.resolve(),
        args.trace,
    )
