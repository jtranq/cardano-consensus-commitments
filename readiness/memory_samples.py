"""Read only public memory counters for the analyser in the reserved partition."""

import json
from pathlib import Path
import time

FIELDS = {"VmHWM", "VmRSS", "RssAnon", "RssFile", "RssShmem"}


def fields(raw, names):
    result = {}
    for line in raw.splitlines():
        key, _, value = line.partition(":")
        if key in names:
            amount, unit = value.split()
            if unit != "kB" or key in result or not amount.isdecimal():
                raise ValueError("bad memory field " + key)
            result[key] = int(amount) * 1024
    if result.keys() != names:
        raise ValueError("incomplete memory sample")
    return result


def progress(path):
    # The analyser buffers output. Only a complete line can give a lower
    # bound on the slot reached when this sample was taken.
    if not path.exists():
        return None
    with path.open("rb") as f:
        f.seek(max(0, path.stat().st_size - 4096))
        rows = f.read(4096).split(b"\n")
    if len(rows) < 2:
        return None
    slot = rows[-2].partition(b"\t")[0]
    return int(slot) if slot.isdigit() else None


def observer(folder, group, out):
    next_scan = 0

    def sample():
        nonlocal next_scan
        active = folder / "active"
        if not active.exists():
            return
        try:
            name = active.read_text()
            for pid in (group / "cgroup.procs").read_text().split():
                proc = Path("/proc") / pid
                if (proc / "comm").read_text().strip() != "db-analyser":
                    continue
                slot = progress(folder / "raw" / (name + ".csv"))
                now = time.monotonic_ns()
                status = (proc / "status").read_text()
                if "VmHWM:" not in status:
                    return
                row = dict(name=name, ns=now, slot=slot, **fields(status, FIELDS))
                # Scanning page tables is more expensive than reading status.
                if now >= next_scan:
                    try:
                        rollup = (proc / "smaps_rollup").read_text()
                        if rollup:
                            row.update(fields(rollup, {"Rss", "LazyFree"}))
                    except PermissionError:
                        pass
                    next_scan = now + 15 * 10**9
                print(json.dumps(row, separators=(",", ":")), file=out, flush=True)
                return
        except (FileNotFoundError, ProcessLookupError):
            # The child may finish between reading cgroup.procs and status.
            return

    return sample
