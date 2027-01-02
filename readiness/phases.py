"""Read the GHC 9.6 RTS eventlog without retaining program arguments or host metadata."""

from collections import defaultdict
import struct


def events(data, *, wall_clock=None, fork_events=None, replay=False, heap=None, node_clocks=None):
    """Decode lengths from the event type table, including variable-length records."""
    cursor = 0

    def take(size):
        nonlocal cursor
        if cursor + size > len(data):
            raise ValueError("truncated eventlog")
        cursor += size
        return data[cursor - size : cursor]

    def number(size):
        return int.from_bytes(take(size), "big")

    if take(8) != b"hdrbhetb":
        raise ValueError("wrong eventlog header")
    widths = {}
    while (tag := take(4)) == b"etb\0":
        kind, width = struct.unpack(">HH", take(4))
        widths[kind] = width
        take(number(4))
        take(number(4))
        if take(4) != b"ete\0":
            raise ValueError("invalid event type")
    if tag != b"hete" or take(8) != b"hdredatb":
        raise ValueError("wrong eventlog section")
    capability = None
    while (kind := number(2)) != 65535:
        when = number(8)
        if kind not in widths:
            raise ValueError("unknown event type")
        length = widths[kind]
        body = take(number(2) if length == 65535 else length)
        if kind == 18:
            capability = struct.unpack(">IQH", body)[2]
        elif kind == 43 and wall_clock is not None:
            _, seconds, nanos = struct.unpack(">IQI", body)
            wall_clock.append(seconds * 10**9 + nanos - when)
        elif heap is not None and kind in (50, 51, 91):
            # HEAP_SIZE is memory in allocated megablocks. HEAP_LIVE is
            # sampled at major collections. BLOCKS_SIZE excludes free blocks.
            _, size = struct.unpack(">IQ", body)
            heap.append((when, kind, size))
        elif replay and kind == 19 and body in (b"trial.begin", b"trial.end"):
            yield when, "ledger", None, "begin" if body == b"trial.begin" else "end"
        elif replay and kind in (200, 201, 202, 203, 204, 205):
            phase = ("mark", "sync", "sweep")[(kind - 200) // 2]
            yield when, phase, None, "begin" if kind % 2 == 0 else "end"
        elif kind == 19 and fork_events is not None and body.startswith(b"fork "):
            _, action, slot, *counters = body.decode("ascii").split()
            if counters:
                remaining, thread, tid = counters
                if thread != "ThreadId":
                    raise ValueError("unknown thread marker")
                fork_events.append([when, action, int(slot), int(remaining), int(tid)])
            else:
                fork_events.append([when, action, int(slot)])
        elif kind == 19 and node_clocks is not None and body.startswith(b"ccclock "):
            node_clocks.append(body.decode("ascii"))
        elif kind == 19 and body.startswith(b"cc "):
            _, action, phase, slot = body.decode("ascii").split()
            yield when, phase, int(slot), action
        elif kind in (9, 10):
            yield when, "gc", capability, "begin" if kind == 9 else "end"
    if cursor != len(data):
        raise ValueError("trailing event data")


def intervals(records):
    # The RTS flushes per-capability buffers independently. A thread can
    # migrate between its two markers. Slot and phase identify the work in
    # this single-producer experiment. Never guess between overlapping spans.
    pending = {}
    for when, phase, slot, action in sorted(records, key=lambda e: e[0]):
        key = phase, slot
        if action == "begin" and key not in pending:
            pending[key] = when
        elif action == "end" and key in pending:
            yield phase, slot, pending.pop(key), when
        else:
            raise ValueError(f"unmatched or overlapping event {key}")
    if pending:
        raise ValueError(f"unterminated events {list(pending)[:3]}")


def summarize(path, samples, role):
    slots = {sample["slot"] for sample in samples}
    spans, pauses = [], []
    count = defaultdict(int)
    for phase, slot, begin, end in intervals(events(path.read_bytes())):
        if phase == "gc":
            pauses.append((begin, end))
        elif slot in slots:
            count[phase] += 1
            spans.append([slot, phase, begin, end])
    # Parallel GC emits a span per participating capability. Count the
    # union of recorded intervals rather than charging overlapping time twice.
    windows = []
    for begin, end in sorted(pauses):
        if windows and begin <= windows[-1][1]:
            windows[-1][1] = max(windows[-1][1], end)
        else:
            windows.append([begin, end])
    if not count["validate.ledger"]:
        raise ValueError("missing ledger events, use a commitment-trace build")
    mode = samples[0]["mode"]
    for op in ["validate", "forge"] if role == "producer" else ["validate"]:
        if bool(count[op + ".tx"]) != (mode in ("tx", "on")):
            raise ValueError(f"transaction timing mismatch in {mode}")
        if bool(count[op + ".hit"] + count[op + ".miss"]) != (mode in ("stake", "on")):
            raise ValueError(f"stake timing mismatch in {mode}")
        if bool(count[op + ".combine"]) != (mode != "off"):
            raise ValueError(f"combined timing mismatch in {mode}")
    return dict(spans=spans, gc=windows), dict(
        gcWindows=len(windows),
        gcNs=sum(b - a for a, b in windows),
        stakeHits=count["validate.hit"],
        stakeMisses=count["validate.miss"],
        prepared=count["prepare.complete"],
        partial=count["prepare.partial"],
    )
