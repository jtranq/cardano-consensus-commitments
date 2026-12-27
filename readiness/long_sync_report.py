"""Check the signed workload and recompute long-chain cold catch-up comparisons."""

import argparse
import csv
from io import BytesIO
from pathlib import Path
from statistics import median

import cbor2

from long_sync import BLOCKS, TXS, MODES, PATHS, read_cbor, sync_order
from measure import h
from readiness_report import change
from scheduled_report import bounds, check_chain, load
from sync_plot import plot
from testnet import read, write
from wan_report import check_payments

CHECKPOINTS = (1026, 4098, BLOCKS)


def collection(prefix, items):
    # Conway's block codec uses indefinite containers above 23 elements.
    data = b"".join(items)
    if len(items) < 24:
        return bytes([prefix + len(items)]) + data
    return bytes([prefix + 31]) + data + b"\xff"


def payment_parts(payments):
    """Rebuild the four hashed body components from the exact payment bytes."""
    bodies, witnesses, metadata = [], [], []
    for i, raw in enumerate(payments):
        stream = BytesIO(raw)
        if stream.read(1) != b"\x84":
            raise ValueError("invalid payment envelope")
        cbor2.load(stream)
        bodies.append(raw[1 : stream.tell()])
        start = stream.tell()
        cbor2.load(stream)
        witnesses.append(raw[start : stream.tell()])
        if stream.read(1) != b"\xf5":
            raise ValueError("invalid payment")
        aux = stream.read()
        if aux != b"\xf6":
            metadata.append(cbor2.dumps(i) + aux)
    parts = (
        collection(128, bodies),
        collection(128, witnesses),
        collection(160, metadata),
        b"\x80",
    )
    return [h(body) for body in bodies], parts


def payment_block(payments):
    ids, parts = payment_parts(payments)
    return ids, (
        sum(map(len, parts)),
        h(b"".join(map(h, parts))),
    )


def workload(folder):
    raw = load(folder, "payments.cbor.gz")
    batches = cbor2.loads(raw)
    with (folder / "traffic.csv").open() as f:
        rows = list(csv.DictReader(f))
    if len(batches) != BLOCKS - 2 or [len(batch) for batch in batches] != [
        int(r["transactions"]) for r in rows
    ]:
        raise ValueError("unexpected block demand")
    ids, expected = zip(*(payment_block(batch) for batch in [[], *batches, []]))
    check_payments(
        raw,
        [[key.hex() for key in batch] for batch in ids[1:-1]],
        counts=(BLOCKS - 2, TXS),
    )
    for mode in MODES.values():
        actual = tuple(
            tuple(cbor2.loads(header)[0][6:8]) for header in read_cbor(folder, mode)
        )
        if actual != expected:
            raise ValueError("signed body sizes or hashes differ from the payments")
    return (
        ids,
        sum(int(r["bodyBytes"]) for r in rows),
        sum(size for size, _ in expected),
    )


def verify(folder):
    ids, demand, actual = workload(folder)
    weights = read_cbor(folder, "weights")
    if sorted(weights[0].values(), reverse=True) != read(
        folder.parent / "weights.json"
    ):
        raise ValueError("unexpected initial weights")
    chains = {}
    for magic, mode in MODES.items():
        record = dict(magic=magic, headers=read_cbor(folder, mode), weights=weights)
        _, chains[mode] = check_chain(record, ids, magic)
    if chains["on"]["bytes"] - chains["off"]["bytes"] != 34 * BLOCKS:
        raise ValueError("unexpected header growth")
    return dict(
        blocks=BLOCKS,
        payments=TXS,
        epochs=len(weights),
        targetBytes=demand,
        bodyBytes=actual,
        chains=chains,
    )


def windows(times, end):
    if len(times) != BLOCKS or times[-1] != end:
        raise ValueError("wrong endpoint")
    observed = [x for x in times if x is not None]
    if any(type(x) is not int or x <= 0 for x in observed) or observed != sorted(
        observed
    ):
        raise ValueError("invalid candidate times")
    if not all(times[n - 1] for n in CHECKPOINTS):
        raise ValueError("missing checkpoint")
    return {
        **{str(n): times[n - 1] for n in CHECKPOINTS},
        "after1026": end - times[1025],
    }


def checked(trial, record, chain, times, paths=PATHS):
    _, role, _ = trial
    if (record["trial"], record["role"], record["mode"]) != trial:
        raise ValueError("wrong trial order")
    if any(record[k] != chain[k] for k in ("tip", "stakeRoot")):
        raise ValueError("incorrect endpoint")
    link = record["link"]
    if (link["targetRttMs"], link["oneWayJitterMs"], link["mbps"]) != (
        *paths[role],
        100,
    ):
        raise ValueError("wrong link parameters")
    if (
        min(record["peakRss"], link["bytes"], link["writes"]) <= 0
        or min(record["swapIn"], record["swapOut"], link["maxLateMs"]) < 0
    ):
        raise ValueError("invalid resource record")
    return windows(times, record["elapsedUs"])


def contrasts(triples):
    estimates = []
    for row in triples:
        off, repeat, on = (row[k] for k in ("off", "repeat", "on"))
        estimates.append(
            dict(
                repeated=change(repeat, off),
                combined=change(on, off),
                bothControls=change(on, (off + repeat) / 2),
            )
        )
    return dict(
        baselineMedianUs=median(r["off"] for r in triples),
        combinedMedianUs=median(r["on"] for r in triples),
        paired=estimates,
        medianAbsBaselinePct=median(abs(e["repeated"]) for e in estimates),
        **{k: bounds([row[k] for row in estimates]) for k in estimates[0]},
    )


def measurements(folder, chains, paths=PATHS, *, order=None):
    runs = read(folder / "runs.json")
    durations = {role: {} for role in PATHS}
    missed = 0
    for trial, rec in zip(sync_order() if order is None else order, runs, strict=True):
        i, role, mode = trial
        times = read_cbor(folder, f"{i}-{role}-{mode}")
        data = checked(trial, rec, chains["off" if mode == "repeat" else mode], times, paths)
        missed += times.count(None)
        durations[role].setdefault(i, {})[mode] = data
    links = {}
    for role, rounds in durations.items():
        links[role] = {
            key: contrasts(
                [
                    {mode: entry[key] for mode, entry in triple.items()}
                    for triple in rounds.values()
                ]
            )
            for key in rounds[0]["off"]
        }
        samples = [r for r in runs if r["role"] == role]
        links[role]["proxy"] = {
            mode: {
                "bytes": bounds(
                    [r["link"]["bytes"] for r in samples if r["mode"] == mode]
                ),
                "maxLateMs": bounds(
                    [r["link"]["maxLateMs"] for r in samples if r["mode"] == mode]
                ),
            }
            for mode in ("off", "repeat", "on")
        }
    return dict(
        peers=len(runs),
        missingEvents=missed,
        links=links,
        swapIn=sum(r["swapIn"] for r in runs),
        swapOut=sum(r["swapOut"] for r in runs),
        peersWithSwap=sum(bool(r["swapIn"] or r["swapOut"]) for r in runs),
    )


def peer_costs(runs, *, order=None):
    """Pair process counters and link bytes within the same trial and path."""
    groups = {role: {} for role in PATHS}
    for key, run in zip(sync_order() if order is None else order, runs, strict=True):
        i, role, mode = key
        if (run["trial"], run["role"], run["mode"]) != key:
            raise ValueError("wrong trial order")
        groups[role].setdefault(i, {})[mode] = {
            "bytes": run["link"]["bytes"],
            "cpuSeconds": run["cpuSeconds"],
            "gcSeconds": run["gcSeconds"],
            "peakRss": run["peakRss"],
        }
    for role, trials in groups.items():
        for field in trials[0]["off"]:
            deltas = []
            percentages = []
            for pair in trials.values():
                off, on = pair["off"][field], pair["on"][field]
                deltas.append(on - off)
                percentages.append(change(on, off))
            yield role, field, median(deltas), bounds(percentages)


def report(folder):
    data = verify(folder)
    result = dict(**data, **measurements(folder, data["chains"]))
    host = read(folder / "environment.json")
    if "isolation" in host:
        from sync_affinity import check_host

        result["isolation"] = check_host(host["isolation"], read(folder / "runs.json"))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    result = report(args.folder)
    path = args.folder / "summary.json"
    chart = args.folder / "paired.svg"
    svg = plot(result["links"])
    if args.write:
        write(path, result)
        chart.write_text(svg)
    elif result != read(path) or chart.read_text() != svg:
        raise ValueError("summary differs from evidence")
    print(
        "Verified signed block bodies, stake commitments and synchronization measurements."
    )

    if "isolation" in result:
        for role, field, delta, pct in peer_costs(read(args.folder / "runs.json")):
            print(
                f"{role} {field} median change {delta:+.6g} "
                f"({pct['median']:+.3f}%, range {pct['min']:+.3f}% to {pct['max']:+.3f}%)"
            )
