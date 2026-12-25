"""Verify the cold WAN comparisons separately from the live three-site experiment."""

import argparse
import csv
import gzip
import json
from datetime import datetime
from pathlib import Path
from statistics import median

import cbor2

from long_sync_report import measurements, verify, bounds, peer_costs, payment_block
from sync_affinity import check_host, check_observations
from sync_plot import plot
from wan_long import PATHS, read, write, sync_order
from wan_report import (
    check_observer,
    check_source,
    comparison,
    load,
    pack,
    report,
    ORDER,
    SITES,
)


def check_build(first, other):
    if any(first[k] != other[k] for k in ("nodeSha256", "cliSha256")):
        raise ValueError("inconsistent binaries")


def check_cold_order(records, *, order=None):
    previous = None
    for trial, row in zip(sync_order() if order is None else order, records, strict=True):
        if trial != (row["trial"], row["role"], row["mode"]):
            raise ValueError("unexpected peer order")
        start, stop = [
            datetime.fromisoformat(row[k]["utc"]) for k in ("before", "after")
        ]
        if row["elapsedUs"] <= 0:
            raise ValueError("nonpositive interval")
        if previous is not None and previous >= start:
            raise ValueError("overlapping trials")
        if row["elapsedUs"] > (stop - start).total_seconds() * 1e6:
            raise ValueError("timing outside peer lifetime")
        previous = stop


def check_attempts(attempts, runs, *, recovery=False):
    # The index identifies the original position, including after a route pause.
    plan = list(sync_order())
    permitted = list(range(len(plan)))
    if recovery:
        remaining = range(15, len(plan))
        permitted = list(range(15)) + [
            i for role in ("near", "far") for i in remaining if plan[i][1] == role
        ]
        if len(runs) not in range(24, 37, 3):
            raise ValueError("recovery requires all UK runs and whole Japan rounds")
        paused = attempts[15:19]
        if [a["outcome"] for a in paused] != ["timeout", "error", "timeout", "timeout"]:
            raise ValueError("missing route interruption")
    completed = 0
    failed = {role: [] for role in PATHS}
    previous = None
    for position, attempt in enumerate(attempts):
        paused = recovery and 15 <= position < 19
        if completed >= len(permitted) or (not recovery and completed >= len(runs)):
            raise ValueError("unexpected extra attempt")
        index = 15 if paused else permitted[completed]
        if attempt["index"] != index:
            raise ValueError("unexpected attempt index")
        key = tuple(attempt[k] for k in ("trial", "role", "mode"))
        if key != plan[index]:
            raise ValueError("unexpected attempt configuration")
        start = datetime.fromisoformat(attempt["launchUtc"])
        if previous is not None and start <= previous:
            raise ValueError("attempt order")
        previous = start
        if attempt["outcome"] == "timeout":
            if attempt.get("timeoutSeconds") != 240 or "elapsedUs" in attempt:
                raise ValueError("invalid timeout record")
            failed[key[1]].append(index)
        elif attempt["outcome"] == "error":
            code = attempt.get("exitCode")
            if type(code) is not int or code == 0 or "elapsedUs" in attempt:
                raise ValueError("invalid worker error record")
            failed[key[1]].append(index)
        elif attempt["outcome"] == "complete" and completed < len(runs):
            row = runs[completed]
            if (
                (row["trial"], row["role"], row["mode"]) != key
                or attempt["elapsedUs"] != row["elapsedUs"]
            ):
                raise ValueError("inconsistent completion")
            completed += 1
        else:
            raise ValueError("inconsistent attempt result")
    if completed != len(runs):
        raise ValueError("incomplete attempt list")
    return failed


def cold(folder, *, recovery=False):
    source = read(folder / "source.json")
    data = verify(folder)
    for mode, chain in data["chains"].items():
        if any(chain[k] != source["expected"][mode][k] for k in ("tip", "stakeRoot")):
            raise ValueError("source tip or active stake disagreement")
    runs = read(folder / "runs.json")
    attempts = read(folder / "attempts.json")
    failures = check_attempts(attempts, runs, recovery=recovery)
    plan = list(sync_order())
    order = (
        [plan[a["index"]] for a in attempts if a["outcome"] == "complete"]
        if recovery else plan
    )
    check_cold_order(runs, order=order)
    data.update(measurements(folder, data["chains"], paths=PATHS, order=order))
    if recovery:
        data["recovery"] = dict(planned=len(plan), completed=len(order), interruptedIndex=15)

    data["source"] = check_observations(
        source["plan"], [source["before"], source["after"]], report_host_swap=True
    )
    for role in PATHS:
        receiver = read(folder / f"{role}.json")
        check_build(source["host"], receiver)
        subset = [r for r in runs if r["role"] == role]
        info = data["links"][role]
        info["host"] = check_host(receiver["plan"], subset, report_host_swap=True)
        probes = [r["probe"]["minRttUs"] for r in subset]
        if min(probes) <= 0:
            raise ValueError("invalid route probe")
        info["rttUs"] = bounds(probes)
        for kind in ("timeout", "error"):
            indices = [
                a["index"] for a in attempts
                if a["role"] == role and a["outcome"] == kind
            ]
            if indices or kind == "timeout":
                info[kind + "Indices"] = indices
        affected = {plan[i][0] for i in failures[role]}
        clean = [
            r["combined"]
            for i, r in enumerate(info["8194"]["paired"])
            if i not in affected
        ]
        info["medianPctWithoutRetriedRounds"] = median(clean) if clean else None
        info["resources"] = {}
    for role, field, delta, pct in peer_costs(runs, order=order):
        data["links"][role]["resources"][field] = dict(delta=delta, percent=pct)
    return data


def check_bodies(blocks, payments):
    offset = 0
    for block in blocks:
        end = offset + len(block["txids"])
        header, _ = cbor2.loads(bytes.fromhex(block["header"]))
        ids, body = payment_block(payments[offset:end])
        if [key.hex() for key in ids] != block["txids"] or body != tuple(header[6:8]):
            raise ValueError("wrong live block body")
        offset = end
    if offset != len(payments):
        raise ValueError("unused payments")


def pack_live(folder, exports, fixture):
    # Preserve a nonconverged control separately. It cannot be a baseline.
    order = ORDER
    if (exports / "retry-off").exists():
        order = (*ORDER[:-1], "retry-off")
        sites = {s: read(exports / "1-off" / s / "worker.json") for s in SITES}
        ends = {s: read(exports / "1-off" / s / "end.json") for s in SITES}
        folder.mkdir(exist_ok=True, parents=True)
        raw = json.dumps(dict(sites=sites, ends=ends), separators=(",", ":")).encode()
        (folder / "1-off-divergent.json.gz").write_bytes(gzip.compress(raw, mtime=0))
    pack(folder, exports, fixture, extended=True, order=order)


def divergent_control(data, weights, batches, payments):
    """Verify the two different empty tips without choosing a winner."""
    records, ends = data["sites"], data["ends"]
    source = records["c"]
    prefix = source["chain"][:-1]
    if ends["c"] != source["blocks"][-1] or source["mode"] != "off":
        raise ValueError("unexpected reference tip")
    if len({ends[s]["hash"] for s in SITES}) != 2 or ends["a"] != ends["b"]:
        raise ValueError("unexpected fork")
    check_bodies(source["blocks"], payments)
    tips = {}
    for site, item in records.items():
        end = ends[site]
        if item["chain"] != [*prefix, end["hash"]] or end["txids"]:
            raise ValueError("fork extends beyond the final empty block")
        if item["site"] != site or any(
            item[k] != source[k]
            for k in ("mode", "start", "duration", "epochSlots", "count")
        ):
            raise ValueError("inconsistent fork configuration")
        check_bodies([end], [])
        # Only the final block differs. All three exports have the same
        # parent chain and epoch weights.
        branch = dict(source, chain=item["chain"], blocks=[*source["blocks"][:-1], end])
        count, slot, stake = check_source(
            branch, weights, batches, records["a"]["submitted"]
        )
        tip = item["tip"]
        if (tip["hash"], tip["slot"], tip["block"], item["stake"]) != (
            end["hash"],
            slot,
            len(prefix),
            stake,
        ):
            raise ValueError("inconsistent fork endpoint")
        tips[site] = dict(hash=end["hash"], slot=slot)
    check_observer(records["b"]["sync"], tips["a"]["hash"], stake)
    return dict(
        start=source["start"],
        commonBlocks=len(prefix),
        tips=tips,
        stake=stake,
        transactions=count,
        epochs=len(source["active"]),
        sites={s: {} for s in SITES},
    )


def live(folder, source, receivers):
    event_file = folder / "events.json"
    counters = read(event_file) if event_file.exists() else None
    split = folder / "1-off-divergent.json.gz"
    order = (*ORDER[:-1], "retry-off") if split.exists() else ORDER
    summary = report(folder, extended=True, order=order)
    with gzip.open(folder / "payments.cbor.gz") as f:
        batches = cbor2.load(f)
    with (folder / "traffic.csv").open() as f:
        demand = list(csv.DictReader(f))
    if [len(b) for b in batches] != [int(r["transactions"]) for r in demand]:
        raise ValueError("inconsistent demand trace")
    payments = [tx for batch in batches for tx in batch]
    if set(summary["trials"]) != set(order):
        raise ValueError("unexpected trial set")
    if split.exists():
        data = load(split)
        trials = summary["trials"]
        diagnostic = divergent_control(
            data,
            read(folder.parent / "weights.json"),
            load(folder / "ids.json.gz"),
            payments,
        )
        if (
            not trials["1-on"]["start"]
            < diagnostic["start"]
            < trials["retry-off"]["start"]
        ):
            raise ValueError("wrong retry order")
        summary["failedControl"] = diagnostic
        summary["supplementalPair"] = comparison(trials["retry-off"], trials["1-on"])
    attempted = (*ORDER, "retry-off") if split.exists() else ORDER
    if counters is not None and set(counters) != set(attempted):
        raise ValueError("missing or unexpected event records")
    for name in attempted:
        if name == "1-off" and split.exists():
            records, trial = data["sites"], diagnostic
        else:
            records = load(folder / f"{name}-sites.json.gz")
            check_bodies(records["c"]["blocks"], payments)
            trial = summary["trials"][name]
        if trial["epochs"] != 8 or trial["transactions"] != 17865:
            raise ValueError("short workload")
        for site in SITES:
            r = records[site]
            check_build(source["host"], r)
            if counters is not None:
                for role in ("producer", "relay"):
                    counts = counters[name][site][role]
                    trace = r["traces"][role]
                    if (
                        counts.get("InvalidBlock", 0)
                        or counts.get("TraceForgedBlock", 0) != len(trace["forged"])
                        or counts.get("TraceAddBlockEvent.SwitchedToAFork", 0)
                        != trace["switches"]
                    ):
                        raise ValueError("inconsistent node event counts")
            if r["duration"] != 2250 or r["epochSlots"] != 4000:
                raise ValueError("unexpected live schedule")
            if r["placement"] != (source if site == "a" else receivers[site])["plan"]:
                raise ValueError("changed processor assignment")
            trial["sites"][site]["host"] = check_observations(
                r["placement"], [r["beforeHost"], r["afterHost"]], report_host_swap=True
            )
    return summary


def save(path, value, create):
    if create:
        write(path, value)
    elif read(path) != value:
        raise ValueError(f"{path} differs from measurements")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cold", type=Path)
    parser.add_argument("--live", type=Path)
    parser.add_argument(
        "--pack", type=Path, nargs=2, metavar=("SITE_EXPORTS", "FIXTURE")
    )
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    result = cold(args.cold)
    save(args.cold / "summary.json", result, args.write)
    chart = args.cold / "paired.svg"
    labels = tuple(
        f"Site A to {site} ({result['links'][role]['rttUs']['median'] / 1000:.1f} ms)"
        for site, role in zip("BC", PATHS, strict=True)
    )
    svg = plot(result["links"], labels)
    if args.write:
        chart.write_text(svg)
    elif chart.read_text() != svg:
        raise ValueError("chart differs from measurements")
    print("Verified cold WAN schedule, signed blocks, endpoints and timings.")
    if args.live:
        if args.pack:
            pack_live(args.live, *args.pack)
        summary = live(
            args.live,
            read(args.cold / "source.json"),
            {"b": read(args.cold / "near.json"), "c": read(args.cold / "far.json")},
        )
        if "failedControl" in summary:
            print(
                "1-off failed convergence. The retry is a supplementary comparison only."
            )
        save(args.live / "summary.json", summary, args.write)
        print("Verified live payments, headers, stake and timing reports.")
