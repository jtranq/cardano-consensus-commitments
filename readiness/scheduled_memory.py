"""Compare live memory at equal heights between two signed schedule runs."""

import argparse
import csv
import gzip
from pathlib import Path
from statistics import median

from isolation_report import pool_costs
from scheduled_report import report
from scheduled import COUNT, order
from testnet import read, write


def at_heights(folder):
    result = {}
    with gzip.open(folder / "residency.csv.gz", "rt") as f:
        for row in csv.DictReader(f):
            height = int(row["height"]) + 1
            if height % 100 and height != COUNT:
                continue
            key = (height, int(row["trial"]), row["mode"])
            if key in result or int(row["liveBytes"]) <= 0:
                raise ValueError("repeated or missing collection")
            result[key] = int(row["liveBytes"])
    output = {}
    for height in [*range(100, COUNT, 100), COUNT]:
        output[str(height)] = {
            m: median(result[height, i, m] - result[height, i, "off"] for i in range(2))
            for m in next(order())
        }
    return output


def compare(original, compact):
    a, b = (read(d / "environment.json") for d in (original, compact))
    for key in ("synthSha256", "nodeSha256"):
        if a.pop(key) == b.pop(key):
            raise ValueError("identical build digests")
    if a != b:
        raise ValueError("different host settings")
    data = {}
    for name, d in [("original", original), ("compact", compact)]:
        result = report(d, original)
        if read(d / "summary.json") != result:
            raise ValueError("published measurements differ")
        data[name] = dict(
            checkpoints=at_heights(d),
            timings=result["timings"]["ranges"],
            residency=result["residency"]["ranges"],
            sync={path: samples["ranges"] for path, samples in result["sync"].items()},
            cold=pool_costs(d),
        )
    return data


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("original", type=Path)
    p.add_argument("compact", type=Path)
    p.add_argument("--write", action="store_true")
    args = p.parse_args()
    result = compare(args.original, args.compact)
    path = args.compact / "comparison.json"
    if args.write:
        write(path, result)
    elif result != read(path):
        raise ValueError("summary differs")
    else:
        print(
            "Verified both builds against the same signed chains and payment batches."
        )
