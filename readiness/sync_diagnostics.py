"""Test header reuse offline and quantify control variation in the recorded peer runs."""

import argparse
from io import BytesIO
from itertools import pairwise
from pathlib import Path
from statistics import median

import cbor2

from fork_schedule import audit, header
from long_sync import BLOCKS, read_cbor, sync_order
from long_sync_report import report as local
from measure import h
from readiness_report import change
from scheduled_report import bounds
from wan_long_report import cold, read, write

# The private fixture is Conway. Keep its outer envelope and body verbatim.
PREFIX = b"\x82\x07\x85"
REF = PREFIX + b"\x58\x20"
WIDTH = len(REF) + 32


def split(raw):
    stream = BytesIO(raw)
    if stream.read(len(PREFIX)) != PREFIX:
        raise ValueError("wrong block envelope")
    cbor2.load(stream)
    point = stream.tell()
    return raw[len(PREFIX) : point], raw[point:]


def pack(raw):
    signed, body = split(raw)
    return REF + h(signed) + body


def restore(frame, expected, cache):
    """Use the requested point, never a peer-selected header at the same slot."""
    if len(expected) != 32 or frame[:WIDTH] != REF + expected:
        raise ValueError("different requested header")
    signed = cache.get(expected)
    if signed is None:
        return None  # The peer must request the full block.
    if h(signed) != expected:
        raise ValueError("different cached header")
    fields, _ = cbor2.loads(signed)
    full = PREFIX + signed + frame[WIDTH:]
    # Check the original byte slices against the header's body size and hash.
    # The node would still perform all normal block validation on this result.
    header(full, tuple(fields[6:8]))
    return full


def round_trip(folder):
    inputs = audit(folder)
    totals = {}
    for mode in inputs:
        blocks = read_cbor(folder, mode)["blocks"]
        saved = 0
        for raw in blocks.values():
            signed, _ = split(raw)
            point = h(signed)
            frame = pack(raw)
            if restore(frame, point, {point: signed}) != raw:
                raise ValueError("changed block bytes")
            saved += len(raw) - len(frame)
        totals[mode] = dict(blocks=len(blocks), savedBytes=saved)
    return totals


def contrast(off, repeat, on):
    """Keep both control comparisons, including rounds where they disagree."""
    a, b = change(on, off), change(on, repeat)
    return dict(
        primary=a,
        alternate=b,
        meanControl=change(on, (off + repeat) / 2),
        repeat=change(repeat, off),
        aboveBoth=min(a, b) >= 1,
        belowBoth=max(a, b) < 1,
    )


def gaps(times):
    # Include startup. A long gap is elapsed time between progress reports.
    # It can contain waiting for peers, runtime pauses and validation.
    if not times or any(t is None for t in times):
        raise ValueError("incomplete candidate times")
    steps = [y - x for x, y in pairwise([0, *times])]
    if min(steps) < 0:
        raise ValueError("decreasing candidate times")
    return {
        str(ms): sum(x for x in steps if x >= ms * 1000) for ms in (50, 100, 250, 1000)
    }


def route(triples, saving):
    rows = []
    for group in triples:
        off, repeat, on = [group[key] for key in ("off", "repeat", "on")]
        delta = on["bytes"] - off["bytes"]
        if off["mbps"] != on["mbps"] or off["mbps"] <= 0:
            raise ValueError("different serialization rates")
        rows.append(
            dict(
                **contrast(off["elapsedUs"], repeat["elapsedUs"], on["elapsedUs"]),
                deltaUs=on["elapsedUs"] - off["elapsedUs"],
                bytes=delta,
                trafficPct=change(on["bytes"], off["bytes"]),
                # Change the transport for BOTH binaries in the model.
                modeledPct=change(
                    on["bytes"] - saving["on"], off["bytes"] - saving["off"]
                ),
                serializationUs=8 * delta / on["mbps"],
                gapsUs={k: on["gaps"][k] - off["gaps"][k] for k in off["gaps"]},
            )
        )
    return dict(
        pairs=rows,
        **{
            k: bounds([x[k] for x in rows])
            for k in (
                "primary",
                "alternate",
                "meanControl",
                "repeat",
                "deltaUs",
                "bytes",
                "trafficPct",
                "modeledPct",
                "serializationUs",
            )
        },
        aboveBoth=sum(x["aboveBoth"] for x in rows),
        belowBoth=sum(x["belowBoth"] for x in rows),
        controlsOutside=sum(abs(x["repeat"]) >= 1 for x in rows),
        medianAbsoluteControlPct=median(abs(x["repeat"]) for x in rows),
        medianGapsUs={
            k: median(x["gapsUs"][k] for x in rows) for k in rows[0]["gapsUs"]
        },
    )


def analyze(folder):
    # Re-run the underlying signature, chain, endpoint and measurement checks.
    stats = (cold if folder.name == "wan-long-sync" else local)(folder)
    if stats != read(folder / "summary.json") or stats["missingEvents"]:
        raise ValueError("different or incomplete measurements")
    saving = {
        mode: chain["bytes"] - 34 * BLOCKS for mode, chain in stats["chains"].items()
    }
    groups = {role: [{} for _ in range(6)] for role in ("near", "far")}
    for (i, role, mode), row in zip(
        sync_order(), read(folder / "runs.json"), strict=True
    ):
        times = read_cbor(folder, f"{i}-{role}-{mode}")
        groups[role][i][mode] = dict(
            elapsedUs=row["elapsedUs"],
            bytes=row["link"]["bytes"],
            mbps=row["link"]["mbps"],
            gaps=gaps(times),
        )
    return dict(
        savingsBytes=saving,
        **{
            role: dict(
                **route(data, saving),
                timeouts=stats["links"][role].get("timeoutIndices", []),
            )
            for role, data in groups.items()
        },
    )


def report(base):
    return dict(
        fixture=round_trip(base / "fork-replay"),
        datasets={
            name: analyze(base / name)
            for name in ("long-sync", "linux-sync", "wan-long-sync")
        },
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("base", type=Path)
    cli.add_argument("--write", action="store_true")
    args = cli.parse_args()
    dest = args.base / "sync-diagnostics.json"
    results = report(args.base)
    if args.write:
        write(dest, results)
    elif results != read(dest):
        raise ValueError("different diagnostics")
    print("Verified both fork fixtures and all 108 completed peer measurements.")
