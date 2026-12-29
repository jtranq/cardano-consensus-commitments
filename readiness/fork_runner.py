"""Run fixed ChainDB arrivals on two CPUs and retain only public event records."""

import argparse
import gzip
from hashlib import file_digest, sha256
from itertools import permutations
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import tempfile
import time

from phases import events, intervals


def design():
    for i, order in enumerate(permutations(("off", "on", "repeat"))):
        for label in order:
            yield f"{i}-{label}", "on" if label == "on" else "off"


def counters():
    mem = Path("/proc/meminfo").read_text().splitlines()
    vm = dict(r.split() for r in Path("/proc/vmstat").read_text().splitlines())
    cpu = dict(
        r.split() for r in Path("/sys/fs/cgroup/cpu.stat").read_text().splitlines()
    )

    def control(key):
        p = Path("/sys/fs/cgroup") / key
        return p.read_text().strip() if p.exists() else None

    cpus = sorted(os.sched_getaffinity(0))
    hardware = Path("/sys/devices/system/cpu")
    return dict(
        swapLimit=control("memory.swap.max"),
        swapBytes=control("memory.swap.current"),
        memoryLimit=control("memory.max"),
        cpuLimit=control("cpu.max"),
        cpuModel=next(
            (
                line.split(":", 1)[1].strip()
                for line in Path("/proc/cpuinfo").read_text().splitlines()
                if line.startswith("model name")
            ),
            platform.machine(),
        ),
        cores=[
            (hardware / f"cpu{n}/topology/thread_siblings_list").read_text().strip()
            for n in cpus
        ],
        swapKiB=int(next(r for r in mem if r.startswith("SwapTotal:")).split()[1]),
        swapIn=int(vm["pswpin"]),
        swapOut=int(vm["pswpout"]),
        throttled=int(cpu["nr_throttled"]),
        throttledUs=int(cpu["throttled_usec"]),
        cpus=cpus,
    )


def check_environment(record):
    if record["swapKiB"] and (record["swapLimit"], record["swapBytes"]) != ("0", "0"):
        raise ValueError("requires a swap-free host or a cgroup with swap disabled")
    if len(set(record["cpus"])) != 2 or len(set(record["cores"])) != 2:
        raise ValueError("requires two separate physical cores")


def extract(path, *, require_phases=True):
    marks, gc, spans = [], [], []
    decoded = intervals(events(path.read_bytes(), fork_events=marks))
    for name, slot, start, end in sorted(decoded, key=lambda r: r[2]):
        if name == "gc":
            if gc and start <= gc[-1][1]:
                gc[-1][1] = max(end, gc[-1][1])
            else:
                gc.append([start, end])
        else:
            spans.append([start, end, slot, name])
    if not marks or (require_phases and not spans) or not gc:
        raise ValueError("incomplete runtime trace")
    return dict(marks=sorted(marks, key=lambda r: r[0]), gc=gc, phases=spans)


def schedule(root):
    raw = (root / "arrivals").read_bytes()
    digest = sha256(raw)
    for path in sorted(root.glob("*.json")):
        digest.update(sha256(path.read_bytes()).digest())
    for row in raw.splitlines():
        slot, _ = map(int, row.split())
        digest.update((root / f"{slot}.block").read_bytes())
    return digest.hexdigest()


def once(binary, root, work, *, require_phases=True, child_rss=False):
    cmd = [
        binary,
        "--config",
        root / "config.json",
        "--db",
        work / "db",
        "--replay-forks",
        root,
        "+RTS",
        "-N2",
        "-M512m",
        "-T",
        "-s",
        "-l-agu",
        "-olrun.eventlog",
        "-RTS",
    ]
    if child_rss:
        # The outer wait4 can include the Python parent's pre-exec footprint.
        # GNU time forks the measured child from a small, fresh process.
        cmd[:0] = ["/usr/bin/time", "-f", "%M", "-o", "child-peak-kib"]
    with (work / "stdout").open("w") as out, (work / "stderr").open("w") as err:
        start = time.monotonic_ns()
        with subprocess.Popen(cmd, cwd=work, stdout=out, stderr=err) as proc:
            _, status, usage = os.wait4(proc.pid, 0)
            elapsed = time.monotonic_ns() - start
            proc.returncode = os.waitstatus_to_exitcode(status)
            if proc.returncode:
                raise RuntimeError((work / "stderr").read_text()[:1200])
    stderr = (work / "stderr").read_text()

    def number(field):
        (n,) = re.findall(r"([0-9,]+) bytes " + field, stderr)
        return int(n.replace(",", ""))

    record = dict(
        elapsedNs=elapsed,
        cpuSeconds=usage.ru_utime + usage.ru_stime,
        peakRssBytes=usage.ru_maxrss * (1 if platform.system() == "Darwin" else 1024),
        allocatedBytes=number("allocated in the heap"),
        residencyBytes=number("maximum residency"),
        **extract(work / "run.eventlog", require_phases=require_phases),
    )
    if child_rss:
        record["childPeakKiB"] = int((work / "child-peak-kib").read_text())
    return record


def run(binary, inputs, folder, smoke):
    folder.mkdir()
    with binary.open("rb") as f:
        build = file_digest(f, "sha256").hexdigest()
    cases = [("smoke", "on")] if smoke else design()
    for label, mode in cases:
        source = inputs / mode
        key = schedule(source)
        before = {} if smoke else counters()
        if not smoke:
            check_environment(before)
        started = time.monotonic_ns()
        with tempfile.TemporaryDirectory(dir=folder) as directory:
            data = once(binary, source, Path(directory))
        after = {} if smoke else counters()
        result = dict(
            startedNs=started,
            name=label,
            mode=mode,
            build=build,
            schedule=key,
            before=before,
            after=after,
            os=platform.system(),
            arch=platform.machine(),
            kernel=platform.release(),
            **data,
        )
        encoded = json.dumps(result, separators=(",", ":")).encode()
        (folder / f"{label}.json.gz").write_bytes(gzip.compress(encoded, mtime=0))
        print(
            label, len(data["marks"]), len(data["phases"]), len(data["gc"]), flush=True
        )
        if not smoke:
            check_environment(after)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("binary", "inputs", "folder"):
        p.add_argument(arg, type=Path)
    p.add_argument("--smoke", action="store_true")
    args = p.parse_args()
    run(args.binary.resolve(), args.inputs.resolve(), args.folder.resolve(), args.smoke)
