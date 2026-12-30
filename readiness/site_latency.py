"""Localize the India p99 miss without changing the full-run comparison."""

import argparse
from dataclasses import dataclass
import json
from math import exp, log
from pathlib import Path
from statistics import median

import cbor2

from sites_report import DATA, STOP, compare, percentile, read, read_cbor, write
from long_sync import encode
import site_timing


@dataclass(frozen=True)
class Block:
    height: int
    epoch: int
    digest: bytes
    txs: int
    scripts: int
    india: int
    latvia: int


def observations(folder):
    chain = read_cbor(folder, "chain")
    txs = iter(t for batch in chain["payments"] for t in batch)
    rows = []
    for sample, header, india, latvia in zip(
        chain["samples"],
        chain["headers"],
        read(folder / "edge.json")["latencyUs"],
        read(folder / "relay.json")["latencyUs"],
        strict=True,
    ):
        if sample["height"] != len(rows) or not all(
            type(t) is int and t > 0 for t in (india, latvia)
        ):
            raise ValueError(
                "expected consecutive heights and positive relay intervals"
            )
        # The site workload has one V2 witness (key 6) per script spend.
        n = sample["txs"]
        scripts = sum(6 in cbor2.loads(next(txs))[1] for _ in range(n))
        rows.append(
            Block(
                len(rows),
                sample["epoch"],
                cbor2.loads(header)[0][7],
                n,
                scripts,
                india,
                latvia,
            )
        )
    return rows


def split(rows):
    """Fit two constant means to log(India / Latvia) on the same signed blocks."""
    y = [log(x.india / x.latvia) for x in rows]
    n = len(y)
    total = sum(y)
    running = 0
    best = -1
    for i, value in enumerate(y[:-1], 1):
        running += value
        if min(i, n - i) * 10 < n:
            continue
        left = running / i
        right = (total - running) / (n - i)
        # Maximizing between-group variation minimizes squared residuals.
        score = i * (n - i) / n * (left - right) ** 2
        if score > best:
            best = score
            result = dict(
                height=rows[i].height,
                before=round(exp(left), 4),
                after=round(exp(right), 4),
            )
    if best < 0:
        raise ValueError("need two or more blocks")
    return result


def counts(rows):
    return dict(blocks=len(rows), above20ms=sum(x.india > 20000 for x in rows))


def window(rows):
    empty = [x.india for x in rows if x.txs == 0]
    return dict(
        **counts(rows),
        indiaP99Us=percentile([x.india for x in rows], 0.99),
        latviaP99Us=percentile([x.latvia for x in rows], 0.99),
        emptyBlocks=len(empty),
        emptyIndiaMedianUs=median(empty) if empty else None,
        tenOrMoreScripts=counts([x for x in rows if x.scripts >= 10])
    )


def describe(rows):
    boundaries = [x for prev, x in zip(rows, rows[1:]) if x.epoch != prev.epoch]
    return dict(
        epochChanges=[dict(height=x.height, indiaUs=x.india) for x in boundaries],
        ratioSplit=split(rows),
        preOutageRatioSplit=split(rows[:STOP]),
        ratioByHeight=[
            dict(
                start=i,
                blocks=len(rows[i : i + 50]),
                median=round(median(b.india / b.latvia for b in rows[i : i + 50]), 4),
            )
            for i in range(0, len(rows), 50)
        ],
    )


def nonempty(rows):
    index = {}
    for row in rows:
        if row.txs:
            if row.digest in index:
                raise ValueError("ambiguous nonempty body")
            index[row.digest] = row
    return index


def matched(control, live):
    a, b = nonempty(control), nonempty(live)
    pairs = [(row, b[key]) for key, row in a.items() if key in b]

    if not pairs:
        return dict(bodies=0, transactions=0)

    def differences(site):
        times = [(getattr(x, site), getattr(y, site)) for x, y in pairs]
        return dict(
            medianDifferenceUs=median(y - x for x, y in times),
            medianRatio=round(median(y / x for x, y in times), 4),
            slower=sum(y > x for x, y in times),
        )

    return dict(
        bodies=len(pairs),
        transactions=sum(x.txs for x, y in pairs),
        india=differences("india"),
        latvia=differences("latvia"),
    )


def group(rows, low, high):
    return [x for x in rows if low <= x.scripts and (high is None or x.scripts <= high)]


def report(folder, binary=None):
    sites = DATA / "sites"
    original = compare(sites)
    k = read_cbor(sites / "live", "genesis")["securityParam"]
    a, b = (observations(sites / arm) for arm in ("control", "live"))
    if not 0 < k < STOP < len(a) == len(b):
        raise ValueError("unexpected site ranges")
    windows = []
    for start, end in [(0, len(a)), (0, k), (k, STOP), (STOP, len(a)), (k, len(a))]:
        control, live = a[start:end], b[start:end]
        windows.append(
            dict(
                first=start,
                last=end - 1,
                upstream=window(control),
                enabled=window(live),
                matched=matched(control, live),
                byScriptCount=[
                    dict(
                        minimum=low,
                        maximum=high,
                        matched=matched(
                            group(control, low, high), group(live, low, high)
                        ),
                    )
                    for low, high in ((0, 0), (1, 3), (4, 9), (10, None))
                ],
            )
        )

    data, checks = site_timing.workload(sites / "live")
    if binary is not None:
        folder.mkdir()
        record = site_timing.measure(binary, data)
        encode(folder / "timings.cbor.gz", record)
    timing = site_timing.summarize(read_cbor(folder, "timings"), data, checks)
    result = dict(
        fullDifference=original["difference"],
        securityParam=k,
        plannedStop=STOP,
        windows=windows,
        upstream=describe(a),
        enabled=describe(b),
        library=timing,
    )
    # Retain the exploratory direct GHC build alongside the Cabal run.
    if (folder / "direct.cbor.gz").exists():
        result["direct"] = site_timing.summarize(
            read_cbor(folder, "direct"), data, checks
        )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument(
        "--measure",
        type=Path,
        help="SiteTiming executable. Requires a new output directory.",
    )
    args = parser.parse_args()
    result = report(args.folder, args.measure)
    path = args.folder / "summary.json"
    if args.measure:
        write(path, result)
    if read(path) != result:
        raise ValueError("site analysis differs from retained records")
    print(json.dumps(result, indent=2))
