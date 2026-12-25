"""CPU placement and resource checks for the Linux long-chain trial."""

import os
from pathlib import Path

from linux_trial import CGROUP, counters


def physical_cpus(cpus):
    topology = {}
    for cpu in cpus:
        path = Path(f"/sys/devices/system/cpu/cpu{cpu}/topology")
        topology[str(cpu)] = [
            int((path / name).read_text())
            for name in ("physical_package_id", "core_id")
        ]
    return topology


def validate_plan(plan):
    roles = plan["roles"]
    sizes = {"off": 2, "on": 2, "peer": 2, "proxy": 1, "driver": 1}
    if {k: len(v) for k, v in roles.items()} != sizes:
        raise ValueError("wrong number of CPUs per role")
    cpus = [cpu for group in roles.values() for cpu in group]
    if not set(cpus) <= set(plan["allowed"]):
        raise ValueError("unavailable CPU")
    cores = [tuple(plan["topology"][str(cpu)]) for cpu in cpus]
    if len(set(cores)) != len(cpus):
        raise ValueError("roles share a physical core")
    if plan["swapLimit"] != "0":
        raise ValueError("swap is enabled")


def pin(cpus):
    allowed = sorted(os.sched_getaffinity(0))
    plan = dict(
        roles=dict(
            off=cpus[:2], on=cpus[2:4], peer=cpus[4:6], proxy=cpus[6:7], driver=cpus[7:]
        ),
        topology=physical_cpus(allowed),
        allowed=allowed,
        cpuLimit=(CGROUP / "cpu.max").read_text().strip(),
        memoryLimit=(CGROUP / "memory.max").read_text().strip(),
        swapLimit=(CGROUP / "memory.swap.max").read_text().strip(),
    )
    validate_plan(plan)
    os.sched_setaffinity(0, plan["roles"]["driver"])
    return plan


def observation():
    return dict(driver=sorted(os.sched_getaffinity(0)), **counters())


def check_host(plan, runs, *, report_host_swap=False):
    records = []
    for run in runs:
        if run["link"]["cpus"] != plan["roles"]["proxy"]:
            raise ValueError("unexpected proxy affinity")
        before, after = run["before"], run["after"]
        records.extend([before, after])
        for k, field in (("pswpin", "swapIn"), ("pswpout", "swapOut")):
            # The proxy interval lies inside the two outer observations.
            if not 0 <= run[field] <= after[k] - before[k]:
                raise ValueError("inconsistent host swap counters")
    return check_observations(plan, records, report_host_swap=report_host_swap)


def check_observations(plan, records, *, report_host_swap=False):
    validate_plan(plan)
    for snap in records:
        if snap["driver"] != plan["roles"]["driver"]:
            raise ValueError("unexpected driver affinity")
        if snap["swapBytes"] or snap["swapLimit"] != "0":
            raise ValueError("swap is enabled")
    for key in ("nrThrottled", "throttledUs"):
        if len({r[key] for r in records}) != 1:
            raise ValueError(f"counter changed during the trial: {key}")
    # /proc/vmstat covers the whole machine, including other cgroups.
    changes = {}
    for key in ("pswpin", "pswpout"):
        values = [r[key] for r in records]
        if sorted(values) != values or (not report_host_swap and len(set(values)) != 1):
            raise ValueError(f"host counter changed during the trial: {key}")
        changes[key] = values[-1] - values[0]
    return dict(
        observations=len(records),
        **({"hostSwapPages": changes} if report_host_swap else {}),
        physicalCores=len({tuple(v) for v in plan["topology"].values()}),
        roles=plan["roles"],
        throttledUs=0,
    )


def gc_elapsed(stderr):
    import re

    # Read the existing RTS report after shutdown. A trace inside the
    # timed interval would change the experiment.
    match = re.search(
        r"^\s*GC\s+time\s+[0-9.]+s\s+\(\s*([0-9.]+)s elapsed\)", stderr, re.M
    )
    if not match:
        raise ValueError("missing GHC collection time")
    return float(match[1])
