"""Recompute the distributed pilot's roots and timings from the site exports."""

import argparse
from hashlib import sha256
import gzip
import json
from pathlib import Path
from statistics import median

import cbor2

from wan import SITES, MAGIC, combine, trie
from wan_sync import compare_sync, matched_prefix, ORDER
from cluster import read, write, PAYMENT
from pair_input import h
from vectors import rows, u64
from readiness_report import change, percentile

NODES = ("producer", "relay")


def check_headers(records, weights, expected):
    source = records["c"]
    chain = source["chain"]
    if not chain or len(chain) != len(source["blocks"]):
        raise ValueError("missing chain")
    if sorted(source["pools"][0].values(), reverse=True) != weights:
        raise ValueError("wrong initial stake")
    stakes = []
    for pools, total in zip(source["pools"], source["active"], strict=True):
        if sum(pools.values()) != total:
            raise ValueError("wrong stake total")
        entries = [bytes.fromhex(key) + u64(value) for key, value in sorted(pools.items())]
        stakes.append(rows(4, entries, total))
    if [root.hex() for root in stakes] != source["stakeRoots"]:
        raise ValueError("wrong stake roots")
    if len(stakes) < 3 or stakes[0] != stakes[1] or stakes[1] == stakes[2]:
        raise ValueError("missing stake rotation")
    ids = []
    deposits = {batch[0] for batch in expected if batch}
    enabled = source["mode"] == "on"
    previous, slot, first = None, -1, 0
    for i, block in enumerate(source["blocks"]):
        raw = bytes.fromhex(block["header"])
        body, signature = cbor2.loads(raw)
        if not signature or h(raw).hex() != chain[i] or block["hash"] != chain[i]:
            raise ValueError("wrong header hash")
        if (body[0], body[1], body[2]) != (i, block["slot"], previous) or body[1] <= slot:
            raise ValueError("header sequence mismatch")
        if (block["height"], block["headerBytes"], block["bodyBytes"]) != (i, len(raw), body[6]):
            raise ValueError("inconsistent block metadata")
        slot = body[1]
        epoch = slot // source["epochSlots"]
        if epoch != block["epoch"]:
            raise ValueError("wrong epoch")
        txs = block["txids"]
        ids.extend(txs)
        if epoch == 0:
            first += sum(tx in deposits for tx in txs)
        tx = trie([bytes.fromhex(x) for x in txs])
        digest = combine(MAGIC, slot, epoch, tx, stakes[epoch])
        if body[10:] != ([digest] if enabled else []) or block["root"] != (
            digest.hex() if enabled else ""
        ):
            raise ValueError("invalid header commitment")
        previous = bytes.fromhex(chain[i])
    if ids != [tx for batch in expected for tx in batch] or len(ids) != records["a"]["submitted"]:
        raise ValueError("payment sequence changed")
    if source["active"][2] - source["active"][0] != first * PAYMENT:
        raise ValueError("unexpected stake change")
    for site in SITES:
        item = records[site]
        if item["site"] != site or any(
            item[k] != source[k]
            for k in ("chain", "mode", "start", "duration", "count", "epochSlots")
        ):
            raise ValueError("inconsistent sites")
        if (item["tip"]["hash"], item["tip"]["block"], item["tip"]["slot"], item["stake"]) != (
            chain[-1],
            len(chain) - 1,
            slot,
            stakes[epoch].hex(),
        ):
            raise ValueError("wrong final tip or stake")
    sync = records["b"]["sync"]
    if [s["role"] for s in sync] != ["resumed", "cold0", "cold1"]:
        raise ValueError("missing observer intervals")
    for s in sync:
        if (s["tip"], s["stake"]) != (chain[-1], stakes[epoch].hex()) or min(
            s["elapsedUs"], s["bytes"]
        ) <= 0:
            raise ValueError("wrong observer tip, stake or timing")
    return len(ids)


def timing(samples):
    observed = [v for v in samples if v is not None]
    if not observed or min(observed) < 0:
        raise ValueError("invalid or empty local timing series")
    return dict(
        observed=len(observed),
        missing=len(samples) - len(observed),
        medianUs=median(observed),
        p99Us=percentile(observed, 0.99),
        maxUs=max(observed),
    )


def duration(trace, key):
    start, end = trace["push"].get(key), trace["valid"].get(key)
    return end - start if start is not None and end is not None else None


def summarize(records, weights, expected):
    count = check_headers(records, weights, expected)
    source = records["c"]
    chain = source["chain"]
    main = set(chain)
    reported = {}
    spans = {}
    producers = {}
    for site, record in records.items():
        trace = record["traces"]["producer"]
        forge = []
        for key, when in trace["forged"].items():
            if key in producers:
                raise ValueError("multiple issuers for one header")
            producers[key] = (site, when)
            start = trace["snapshots"].get(str(trace["slots"][key]))
            forge.append(None if start is None else when - start)
        reported[site] = dict(
            forge=timing(forge),
            leaders=trace["leaders"],
            forged=len(forge),
            offChain=len(set(trace["forged"]) - main),
            switches={name: record["traces"][name]["switches"] for name in NODES},
            validation={
                name: timing([duration(record["traces"][name], key) for key in chain])
                for name in NODES
            },
            peakRss={name: usage["peakRss"] for name, usage in record["resources"].items()},
            linkBytes=record["links"],
        )
    for key in chain:
        site, when = producers[key]
        for dest in SITES:
            if dest == site:
                continue
            observed = records[dest]["traces"]["relay"]["valid"].get(key)
            if observed is None:
                continue
            # Endpoint probes bound clock uncertainty only at probe time.
            origin = records[site]
            offset = median(origin[p][dest]["offsetUs"] for p in ("before", "after"))
            spans.setdefault(site + dest, []).append(round(observed - when - offset))
    if len(spans) != 6:
        raise ValueError("missing propagation paths")
    return dict(
        mode=source["mode"],
        start=source["start"],
        blocks=len(chain),
        transactions=count,
        tip=chain[-1],
        chainSha256=sha256(b"".join(map(bytes.fromhex, chain))).hexdigest(),
        epochs=len(source["active"]),
        activeStake=source["active"],
        bodyBytes=sum(b["bodyBytes"] for b in source["blocks"]),
        headerBytes=sum(b["headerBytes"] for b in source["blocks"]),
        sites=reported,
        paths={
            path: dict(samples=len(t), medianUs=median(t), p99Us=percentile(t, 0.99))
            for path, t in sorted(spans.items())
        },
        interruptedHeight=records["b"]["interrupted"]["block"],
        syncUs={row["role"]: row["elapsedUs"] for row in records["b"]["sync"]},
    )


def comparison(off, on):
    if off["mode"] != "off" or on["mode"] != "on" or off["transactions"] != on["transactions"]:
        raise ValueError("mismatched comparisons")
    result = {}
    for site in SITES:
        x, y = off["sites"][site], on["sites"][site]
        result[site] = dict(
            forgeP99DeltaUs=y["forge"]["p99Us"] - x["forge"]["p99Us"],
            validationP99DeltaUs={
                r: y["validation"][r]["p99Us"] - x["validation"][r]["p99Us"] for r in NODES
            },
            peakRssPercent={r: change(y["peakRss"][r], x["peakRss"][r]) for r in x["peakRss"]},
        )

    def cold(s):
        return median(s["syncUs"][name] for name in ("cold0", "cold1"))

    return dict(
        sites=result,
        coldElapsedPercent=change(cold(on), cold(off)),
        resumedElapsedPercent=change(on["syncUs"]["resumed"], off["syncUs"]["resumed"]),
        blockCountPercent=change(on["blocks"], off["blocks"]),
    )


def load(path):
    with gzip.open(path, "rt") as f:
        return json.load(f)


def report(folder):
    weights = read(folder.parent / "weights.json")
    batches = load(folder / "ids.json.gz")
    trials = {}
    for path in sorted(folder.glob("*-sites.json.gz")):
        records = load(path)
        name = path.name.removesuffix("-sites.json.gz")
        if records["a"]["mode"] != name.split("-")[-1] or records["a"]["count"] != 1024:
            raise ValueError("unexpected measurement mode or workload")
        trials[name] = summarize(records, weights, batches[: records["a"]["count"]])
    pairs = [comparison(trials[f"{i}-off"], trials[f"{i}-on"]) for i in range(2)]
    if not (
        trials["0-off"]["start"]
        < trials["0-on"]["start"]
        < trials["1-on"]["start"]
        < trials["1-off"]["start"]
    ):
        raise ValueError("wrong replay order")
    summary = dict(trials=trials, pairs=pairs)
    if (folder / "matched.json").exists():
        schedule = matched_prefix(
            {name: load(folder / f"{name}-sites.json.gz")["c"] for name in ORDER}
        )
        summary["matched"] = dict(
            schedule=schedule, **compare_sync(schedule, read(folder / "matched.json"))
        )
    return summary


def pack(folder, inputs, fixture):
    """Select public evidence from each host. Skip node logs and signing material."""
    folder.mkdir(parents=True, exist_ok=True)

    def save(name, data):
        raw = json.dumps(data, separators=(",", ":")).encode()
        (folder / name).write_bytes(gzip.compress(raw, mtime=0))

    batches = read(fixture / "ids.json")
    if len(batches) != 1024 or sum(map(len, batches)) != 8919:
        raise ValueError("expected the full demand trace")
    save("ids.json.gz", batches)
    sources = {}
    for name in (*ORDER, "stock"):
        if name == "stock" and not (inputs / name).exists():
            continue
        records = {s: read(inputs / name / s / "worker.json") for s in SITES}
        summarize(records, read(folder.parent / "weights.json"), batches)
        save(name + "-sites.json.gz", records)
        if name in ORDER:
            sources[name] = records["c"]
    write(inputs / "schedule.json", matched_prefix(sources))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--pack", type=Path, nargs=2, metavar=("SITE_EXPORTS", "FIXTURE"))
    args = parser.parse_args()
    if args.pack:
        pack(args.folder, *args.pack)
    result = report(args.folder)
    if args.output:
        write(args.output, result)
    elif result != read(args.folder / "summary.json"):
        raise ValueError("published report differs")
    else:
        print("Verified all distributed trials and comparisons.")
