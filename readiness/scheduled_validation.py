"""Interleave both builds and time ChainDB validation at matching block points."""

import argparse
import csv
import gzip
from hashlib import sha256
from pathlib import Path
import tempfile

import cbor2

from scheduled import COUNT, STEP, FIELDS, inspect, order, run_one
from scheduled_report import bounds, check_run, differences, load, verify
from readiness_report import percentile
from linux_trial import counters, digest
from testnet import read, write


def design():
    names = {
        "off": "off",
        "repeat": "repeat",
        "tx": "compactOff",
        "stake": "compactOn",
        "on": "on",
    }
    for i, row in enumerate(order()):
        for mode in row:
            yield i, names[mode]


def network(label):
    return "on" if label in ("on", "compactOn") else "off"


def validated(stdout, rows):
    records = (line for line in stdout.splitlines() if line.startswith("validated,"))
    for line, row in zip(records, rows, strict=True):
        _, slot, ns = line.split(",")
        if row["slot"] != int(slot) or not 0 < int(ns) <= row["adoptionNs"]:
            raise ValueError("unexpected validation point or duration")
        yield dict(row, validationNs=int(ns))


def run(original, compact, work, fixture, output):
    output.mkdir()
    ids = read(work / "ids.json")
    chains = verify(fixture, cbor2.loads(load(fixture, "ids.cbor.gz")))
    write(
        output / "binaries.json",
        dict(original=digest(original), compact=digest(compact)),
    )
    data = []
    with gzip.open(output / "validation.csv.gz", "wt") as stream:
        writer = csv.DictWriter(
            stream,
            fieldnames=("trial", "mode", *FIELDS, "validationNs"),
            lineterminator="\n",
        )
        writer.writeheader()
        for i, label in design():
            binary = compact if label.startswith("compact") else original
            mode = network(label)
            with tempfile.TemporaryDirectory(dir=work) as folder:
                dest = Path(folder)
                before = counters()
                rows, rec = run_one(binary, work, mode, dest, ids)
                after = counters()
                headers = sha256(
                    b"".join(b[2] for b in inspect(dest / "db", ids))
                ).hexdigest()
                if headers != chains[mode]["headers"]:
                    raise ValueError("different scheduled chain")
                for row in validated((dest / "stdout").read_text(), rows):
                    writer.writerow(dict(trial=i, mode=label, **row))
                data.append(
                    dict(
                        trial=i,
                        mode=label,
                        headers=headers,
                        before=before,
                        after=after,
                        **rec,
                    )
                )
                write(output / "processes.json", data)
                print("validated", i, label, len(rows), flush=True)


def report(fixture, output):
    ids = cbor2.loads(load(fixture, "ids.cbor.gz"))
    chains = verify(fixture, ids)
    groups = [{} for _ in order()]
    data = read(output / "processes.json")
    with gzip.open(output / "validation.csv.gz", "rt") as stream:
        rows = csv.DictReader(stream)
        for (i, label), r in zip(design(), data, strict=True):
            if (
                r["mode"] != label
                or check_run(dict(r, mode=network(label)), (i, network(label)), chains)[
                    "headers"
                ]
                != r["headers"]
            ):
                raise ValueError("different header sequence or build order")
            times = {"forgeNs": [], "validationNs": []}
            for j, batch in enumerate(ids):
                row = next(rows)
                if (
                    int(row["trial"]),
                    row["mode"],
                    int(row["height"]),
                    int(row["slot"]),
                    int(row["txs"]),
                ) != (i, label, j, j * STEP, len(batch)):
                    raise ValueError("validation schedule differs")
                if (
                    min(int(row[k]) for k in times) <= 0
                    or int(row["validationNs"]) > int(row["adoptionNs"])
                    or int(row["liveBytes"])
                ):
                    raise ValueError("invalid validation timing")
                for k, values in times.items():
                    values.append(int(row[k]))
            groups[i][label] = dict(
                peakRss=r["peakRss"],
                **{k: percentile(v, 0.99) for k, v in times.items()},
            )
        if len(ids) != COUNT or next(rows, None) is not None:
            raise ValueError("incorrect block count")
    paired = []
    for g in groups:
        paired.append(
            dict(
                repeat=differences(g["off"], g["repeat"]),
                original=differences(g["off"], g["on"]),
                compact=differences(g["compactOff"], g["compactOn"]),
                buildControl=differences(g["off"], g["compactOff"]),
            )
        )
    ranges = {
        m: {k: bounds([d[m][k] for d in paired]) for k in paired[0][m]}
        for m in paired[0]
    }
    return dict(raw=groups, paired=paired, ranges=ranges)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("fixture", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--run", type=Path, nargs=3, metavar=("ORIGINAL", "COMPACT", "WORK"))
    args = p.parse_args()
    if args.run:
        run(*(path.resolve() for path in args.run), args.fixture, args.output)
    result = report(args.fixture, args.output)
    path = args.output / "summary.json"
    if args.run:
        write(path, result)
    elif read(path) != result:
        raise ValueError("validation summary differs")
    else:
        print("Verified all interleaved validation measurements.")
