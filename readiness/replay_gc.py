"""Compare validation p99 around observed major collections in the Linux replay."""

import argparse
import csv
from gzip import open as gzip_open
from itertools import groupby
import json
from pathlib import Path

from pilot import digest
from pilot_timings import header, run_order
from readiness_report import percentile

WIDTHS = (100, 250, 500)


def extract(directory, raw, order):
    hashes = {
        name: h
        for h, name in (s.split() for s in (directory / "raw.sha256").read_text().splitlines())
    }
    events = []
    for name in order:
        path = raw / f"{name}.csv"
        if digest(path) != hashes[path.name]:
            raise ValueError(f"wrong analyser output for {name}")
        with path.open() as stream:
            reader = csv.reader(stream, delimiter="\t")
            columns = next(reader)
            slot, count = map(columns.index, ("slot", "majGcCount"))
            events.extend((name, row[slot], row[count]) for row in reader if int(row[count]))
    with (directory / "major-gc.csv").open("w") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(["run", "slot", "majGcCount"])
        writer.writerows(events)


def sensitivity(off, on, markers):
    # Remove the same slots in both arms, even when only one saw a collection.
    def delta(skip):
        def p99(times):
            return percentile([v for i, v in enumerate(times) if i not in skip], 0.99)

        return p99(on) - p99(off)

    result = dict(allNs=delta(set()))
    result["markerNs"] = delta(markers) if markers else result["allNs"]
    for n in WIDTHS:
        for side, direction in (("before", -1), ("after", 1)):
            skip = {i + direction * j for i in markers for j in range(n + 1)}
            result[f"{side}{n}Ns"] = delta(skip) if skip else result["allNs"]
    return result


def report(directory, order):
    events = {name: set() for name in order}
    with (directory / "major-gc.csv").open() as f:
        for row in csv.DictReader(f):
            slots = events[row["run"]]
            slot = int(row["slot"])
            if slot in slots or int(row["majGcCount"]) <= 0:
                raise ValueError("invalid collection record")
            slots.add(slot)
    rows = []
    with gzip_open(directory / "timings.csv.gz", "rt") as f:
        reader = csv.reader(f)
        if next(reader) != header(order):
            raise ValueError("unexpected timing columns")
        for epoch, group in groupby(reader, key=lambda r: int(r[0])):
            blocks = list(group)
            index = {int(r[1]): i for i, r in enumerate(blocks)}
            times, markers = {}, {}
            for j, name in enumerate(order):
                times[name] = [int(r[3 + 2 * j]) * 1000 + int(r[4 + 2 * j]) for r in blocks]
                hits = events[name].intersection(index)
                markers[name] = {index[s] for s in hits}
                events[name] -= hits
            for pair in range(len(order) // 2):
                off, on = f"{pair}-off", f"{pair}-on"
                rows.append(
                    dict(
                        epoch=epoch,
                        pair=pair,
                        offMarkers=len(markers[off]),
                        onMarkers=len(markers[on]),
                        **sensitivity(times[off], times[on], markers[off] | markers[on]),
                    )
                )
    expected = {}
    for name in order:
        pair, mode = name.split("-")
        with (directory / f"{name}.csv").open() as stream:
            for r in csv.DictReader(stream):
                key = (int(r["epoch"]), int(pair))
                sign = 1 if mode == "on" else -1
                expected[key] = expected.get(key, 0) + sign * int(r["validationP99Ns"])
    if {(r["epoch"], r["pair"]): r["allNs"] for r in rows} != expected:
        raise ValueError("unfiltered comparisons disagree with the original replay")
    if any(events.values()):
        raise ValueError("collection outside timing archive")
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--extract-from", type=Path, help="original analyser output directory")
    args = parser.parse_args()
    state = json.loads((args.directory / "pilot.json").read_text())
    order = run_order(state, interrupted=not state["verified"])
    if args.extract_from:
        extract(args.directory, args.extract_from, order)
    rows = report(args.directory, order)
    path = args.directory / "gc-windows.csv"
    if args.extract_from:
        with path.open("w") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    with path.open() as stream:
        if rows != [{k: int(v) for k, v in r.items()} for r in csv.DictReader(stream)]:
            raise ValueError("window comparisons disagree")
    print(f"Checked {len(rows)} epoch comparisons.")
