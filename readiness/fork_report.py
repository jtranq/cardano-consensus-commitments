"""Reconstruct selected branches and compare validation intervals on the same blocks."""

import argparse
from bisect import bisect_left
from collections import Counter
import gzip
from pathlib import Path
from statistics import median

import cbor2

from fork_evidence import pack
from fork_trial import CONTROL, EPOCH, K, MAGIC, ORDER, RTT, SECONDS, SITES, SLOT
from readiness_report import percentile
from wan_report import check_payments, check_source, load, read, timing, write
from wan_long_report import check_bodies

# f = 99/100. RUPD forces unfinished work strictly after two windows.
FORCE = 2 * ((4 * K * 100 + 98) // 99)


def deadlines(blocks):
    first = {}
    for b in blocks:
        epoch, offset = divmod(b["slot"], EPOCH)
        if offset > FORCE:
            first.setdefault(epoch, b["hash"])
    return set(first.values())


def stats(values):
    if not values:
        return dict(count=0)
    return dict(
        count=len(values),
        medianUs=median(values),
        p99Us=percentile(values, 0.99),
        maxUs=max(values),
    )


def previous_tips(trace, chain, switches=None):
    """Match the published first push and first validation by hash."""
    previous = None
    main = set(chain)
    rows = {}
    for h, stop in sorted(trace["valid"].items(), key=lambda x: x[1]):
        start = trace["push"][h]
        if stop < start:
            raise ValueError("negative validation interval")
        if h in main:
            inferred = previous is not None and previous not in main
            if switches is not None and inferred != switches[h]:
                raise ValueError("previous-tip inference disagrees with selection")
            rows[h] = dict(us=stop - start, switch=inferred)
        previous = h
    return rows


def describe(rows, cutoff):
    dur = {h: r["us"] for h, r in rows.items()}
    q = percentile(list(dur.values()), 0.99)
    tail = {h for h, v in dur.items() if v >= q}
    switch = {h for h, r in rows.items() if r["switch"]}
    rest = set(rows) - cutoff
    groups = dict(
        all=dur.keys(),
        switch=switch,
        extension=set(rows) - switch,
        deadline=set(rows) & cutoff,
        other=rest,
        otherSwitch=rest & switch,
        otherExtension=rest - switch,
    )
    return dict(
        **{k: stats([dur[h] for h in ids]) for k, ids in groups.items()},
        tail=dict(
            count=len(tail),
            switch=len(tail & switch),
            deadline=len(tail & cutoff),
            both=len(tail & cutoff & switch),
        ),
    )


def paired(traces, cutoff):
    # Each hash gets one vote, regardless of how many sites took each path.
    result = {}
    for role in "pr":
        samples = [t for key, t in traces.items() if key[1] == role]
        deltas = {}
        for h in set.intersection(*(set(t) for t in samples)):
            a = [t[h]["us"] for t in samples if t[h]["switch"]]
            b = [t[h]["us"] for t in samples if not t[h]["switch"]]
            if a and b:
                deltas[h] = median(a) - median(b)
        result[role] = dict(
            all=stats(list(deltas.values())),
            other=stats([v for h, v in deltas.items() if h not in cutoff]),
        )
    return result


def archived(folder):
    published = read(folder / "summary.json")
    report = {}
    for label in ("0-off", "0-on", "1-on", "retry-off"):
        records = load(folder / f"{label}-sites.json.gz")
        src = records["c"]
        cutoff = deadlines(src["blocks"])
        nodes, samples = {}, {}
        for site, record in records.items():
            for role, trace in record["traces"].items():
                key = site + role[0]
                rows = previous_tips(trace, src["chain"])
                original = published["trials"][label]["sites"][site]["validation"][role]
                if (
                    timing([rows[h]["us"] if h in rows else None for h in src["chain"]])
                    != original
                ):
                    raise ValueError("different WAN measurements")
                nodes[key] = describe(rows, cutoff)
                nodes[key]["missing"] = original["missing"]
                nodes[key]["missingDeadlines"] = len(cutoff - rows.keys())
                samples[key] = rows
        report[label] = dict(nodes=nodes, paired=paired(samples, cutoff))
    return report


def candidates(events, forged):
    """Replay ChainDB's ordered pushes. The selection event precedes ValidCandidate."""
    selected = []
    pending = []
    switched = False
    previous = -1
    goal = None
    for us, h, kind, *details in events:
        if us < previous or h not in forged:
            raise ValueError("unknown or unordered event")
        previous = us
        if kind == "push":
            if not pending:
                first, goal = details
            if switched or details != [first, goal] or (not pending and first != h):
                raise ValueError("changed candidate")
            parent, height, slot = forged[h]
            if height < 0 or (height and forged[parent][2] >= slot):
                raise ValueError("non-increasing slot or negative height")
            if not pending:
                if height > len(selected) or parent != (
                    selected[height - 1] if height else None
                ):
                    raise ValueError("unknown intersection")
                rollback = len(selected) - height
                intersection = height
            elif parent != pending[-1][1] or height != intersection + len(pending):
                raise ValueError("broken suffix")
            pending.append((us, h, slot))
            continue
        if not pending or h != goal or h != pending[-1][1] or details:
            raise ValueError("wrong candidate tip")
        if kind == "switch" and not switched:
            switched = True
            continue
        if kind != "valid" or switched != bool(rollback):
            raise ValueError("wrong switch event")
        if us <= pending[-1][0]:
            raise ValueError("empty validation interval")
        selected[intersection:] = [x[1] for x in pending]
        yield pending, us, rollback
        pending = []
        switched = False
    if pending:
        raise ValueError("unfinished candidate")


def overlap(windows, starts, a, b):
    total = 0
    i = max(0, bisect_left(starts, a) - 1)
    while i < len(windows) and windows[i][0] < b:
        lo, hi = windows[i]
        total += max(0, min(hi, b) - max(lo, a))
        i += 1
    return total


def summarize(data):
    # Sum disjoint phase spans for a single block before taking p99.
    return {
        field: stats([r[field] for r in data if r[field] is not None])
        for field in (
            "us",
            "wholeUs",
            "markedUs",
            "wholeMarkedUs",
            "gcUs",
            "insideUs",
            "ledgerUs",
            "markedGcUs",
        )
    }


def analyze(trace, forged, chain, cutoff, enabled):
    gc = trace["gc"]
    starts = [a for a, b in gc]
    if any(a > b for a, b in gc) or any(x[1] > y[0] for x, y in zip(gc, gc[1:])):
        raise ValueError("invalid collection windows")
    phases = trace["phases"]
    index = 0
    samples = {}
    pushed = {}
    valid = {}
    switches = {}
    counts = Counter()
    overhang = 0
    misaligned = []
    for blocks, stop, depth in candidates(trace["events"], forged):
        whole_marked = 0
        for j, (start, h, slot) in enumerate(blocks):
            pushed.setdefault(h, start)
            end = blocks[j + 1][0] if j + 1 < len(blocks) else stop
            # ChainDB applies blocks serially. Verify the slot for every
            # marker as well as the order of applications.
            if index >= len(phases) or phases[index][3] != "validate.ledger":
                raise ValueError("missing ledger phase")
            group = [phases[index]]
            index += 1
            while index < len(phases) and phases[index][3] != "validate.ledger":
                group.append(phases[index])
                index += 1
            labels = Counter(x[3] for x in group)
            if (
                labels["validate.tx"] != enabled
                or labels["validate.combine"] != enabled
                or labels["validate.hit"] + labels["validate.miss"] != enabled
                or labels["prepare.partial"] + labels["prepare.complete"] > int(enabled)
                or set(labels)
                - {
                    "validate.ledger",
                    "validate.tx",
                    "validate.combine",
                    "validate.hit",
                    "validate.miss",
                    "prepare.partial",
                    "prepare.complete",
                }
            ):
                raise ValueError(f"unexpected phase counts {labels}")
            if any(t != slot or b < a for a, b, t, k in group):
                raise ValueError("phase slot mismatch")
            if any(x[1] > y[0] for x, y in zip(group, group[1:])):
                raise ValueError("overlapping validation phases")
            outside = max(start * 1000 - group[0][0], group[-1][1] - end * 1000)
            if outside > 1000:
                misaligned.append(slot)
            overhang = max(overhang, outside)
            marked = sum(b - a for a, b, _, _ in group[1:])
            whole_marked += marked
            counts.update(labels)
        if h in valid:
            raise ValueError("repeated selected tip")
        valid[h] = stop
        switches[h] = depth > 0
        samples[h] = dict(
            us=stop - start,
            wholeUs=stop - blocks[0][0],
            switch=depth > 0,
            rollback=depth,
            width=len(blocks),
            insideUs=overlap(gc, starts, group[0][0], group[-1][1]) / 1000,
            ledgerUs=(group[0][1] - group[0][0]) / 1000,
            markedUs=marked / 1000,
            markedGcUs=sum(overlap(gc, starts, a, b) for a, b, _, _ in group[1:])
            / 1000,
            wholeMarkedUs=whole_marked / 1000,
            gcUs=overlap(gc, starts, start * 1000, stop * 1000) / 1000,
        )
    # One wall-clock step makes the initial offset unreliable. Withhold
    # all cross-clock overlaps for the process, including earlier blocks.
    if misaligned:
        for sample in samples.values():
            sample["gcUs"] = None
    if not samples or index != len(phases):
        raise ValueError("unused event markers")
    old = previous_tips(dict(push=pushed, valid=valid), chain, switches)
    rows = {h: samples[h] for h in old}
    if any(r["us"] != old[h]["us"] for h, r in rows.items()):
        raise ValueError("repeated push changed the original interval")
    result = describe(rows, cutoff)
    slow = [r for r in rows.values() if r["us"] >= result["all"]["p99Us"]]
    result.update(
        maxOverhangUs=overhang / 1000,
        misalignedPushes=len(misaligned),
        firstMisalignedSlot=misaligned[0] if misaligned else None,
        selected=len(samples),
        allSwitches=sum(switches.values()),
        pushed=len(pushed),
        missingPushes=len(set(chain) - pushed.keys()),
        missing=len(chain) - len(rows),
        missingDeadlines=len(cutoff - rows.keys()),
        markers=dict(counts),
        rollbackDepths={
            str(k): v for k, v in Counter(r["rollback"] for r in rows.values()).items()
        },
        measured=summarize(list(rows.values())),
        multiple=summarize([r for r in rows.values() if r["width"] > 1]),
        switchTimings=summarize([r for r in rows.values() if r["switch"]]),
        extensionTimings=summarize([r for r in rows.values() if not r["switch"]]),
        deadlineTimings=summarize([r for h, r in rows.items() if h in cutoff]),
        slow=summarize(slow),
        slowWithMsOfGc=None if misaligned else sum(r["gcUs"] >= 1000 for r in slow),
        slowWithMajorityGc=None
        if misaligned
        else sum(2 * r["gcUs"] > r["us"] for r in slow),
        slowWithMsInside=sum(r["insideUs"] >= 1000 for r in slow),
        slowWithMsOfMarkers=sum(r["markedUs"] >= 1000 for r in slow),
        slowMarksOverMs=[
            dict(
                block=h,
                elapsedUs=r["us"],
                markedUs=r["markedUs"],
                overlappingGcUs=r["markedGcUs"],
            )
            for h, r in rows.items()
            if r["us"] >= result["all"]["p99Us"] and r["markedUs"] >= 1000
        ],
    )
    return result, rows


def local_run(r, name, weights, batches, payments):
    enabled = name.endswith("-on")
    if (
        r["name"],
        r["epochSlots"],
        r["slotSeconds"],
        r["seconds"],
        r["magic"],
        r["rtt"],
    ) != (name, EPOCH, SLOT, SECONDS, MAGIC if enabled else CONTROL, RTT):
        raise ValueError("unexpected trial parameters")
    if set(r["tips"]) != set(SITES) or set(r["branches"]) != {
        t["hash"] for t in r["tips"].values()
    }:
        raise ValueError("missing relay tips")
    if len(r["active"]) != 4 or set(r["traces"]) != {
        s + k for s in SITES for k in "pr"
    }:
        raise ValueError("incomplete network")
    for key, blocks in r["branches"].items():
        chain = [b["hash"] for b in blocks]
        if chain[-1] != key:
            raise ValueError("wrong branch tip")
        source = dict(r, chain=chain, blocks=blocks, mode="on" if enabled else "off")
        _, slot, stake = check_source(source, weights, batches, r["payments"])
        check_bodies(blocks, payments)
        for i, b in enumerate(blocks):
            if r["forged"][b["hash"]] != [chain[i - 1] if i else None, i, b["slot"]]:
                raise ValueError("inconsistent forged block")
        for site, tip in r["tips"].items():
            if tip["hash"] == key and (tip["slot"], tip["block"], r["stake"][site]) != (
                slot,
                len(chain) - 1,
                stake,
            ):
                raise ValueError("wrong endpoint")
    branches = list(r["branches"].values())
    upto = 0
    for items in zip(*branches):
        if len({x["hash"] for x in items}) != 1:
            break
        upto += 1
    blocks = branches[0][:upto]
    cutoff = deadlines(blocks)
    chain = [b["hash"] for b in blocks]
    nodes, samples = {}, {}
    for role, trace in r["traces"].items():
        nodes[role], samples[role] = analyze(trace, r["forged"], chain, cutoff, enabled)
        if role[1] == "r" and trace["events"][-1][1] != r["tips"][role[0]]["hash"]:
            raise ValueError("selection does not end at the observed relay tip")
    return dict(
        commonBlocks=upto,
        converged=len(branches) == 1,
        swapPages=r["swapPages"],
        nodes=nodes,
        paired=paired(samples, cutoff),
    )


def local(folder):
    weights = read(folder.parent / "weights.json")
    batches = load(folder / "ids.json.gz")
    raw = gzip.decompress((folder / "payments.cbor.gz").read_bytes())
    check_payments(raw, batches)
    payments = [p for b in cbor2.loads(raw) for p in b]
    result = {}
    stop = 0
    builds = set()
    for label in ORDER:
        r = load(folder / f"{label}.json.gz")
        if r["start"] <= stop:
            raise ValueError("unexpected order")
        stop = r["start"] + SECONDS
        builds.add((r["node"], r["cli"]))
        result[label] = local_run(r, label, weights, batches, payments)
    if len(builds) != 1:
        raise ValueError("build changed")
    return result


def totals(runs):
    # Count membership after taking the percentile within each node and run.
    # Pooling times first would change which observations are in the tail.
    result = {}
    for mode in ("off", "on"):
        nodes = [
            n
            for label, run in runs.items()
            if label.endswith("-" + mode)
            for n in run["nodes"].values()
        ]
        result[mode] = dict(
            observed=sum(n["all"]["count"] for n in nodes),
            switches=sum(n["switch"]["count"] for n in nodes),
            deadlines=sum(n["deadline"]["count"] for n in nodes),
            missing=sum(n["missing"] for n in nodes),
            missingDeadlines=sum(n["missingDeadlines"] for n in nodes),
            tail={k: sum(n["tail"][k] for n in nodes) for k in nodes[0]["tail"]},
        )
        if "measured" in nodes[0]:
            result[mode].update(
                missingPushes=sum(n["missingPushes"] for n in nodes),
                slowWithMajorityGc=sum(
                    n["slowWithMajorityGc"]
                    for n in nodes
                    if n["slowWithMajorityGc"] is not None
                ),
                slowWithMsInside=sum(n["slowWithMsInside"] for n in nodes),
                slowWithAlignedClock=sum(n["slow"]["gcUs"]["count"] for n in nodes),
                slowWithMsOfGc=sum(
                    n["slowWithMsOfGc"]
                    for n in nodes
                    if n["slowWithMsOfGc"] is not None
                ),
                slowWithMsOfMarkers=sum(n["slowWithMsOfMarkers"] for n in nodes),
                multiBlock=sum(n["multiple"]["us"]["count"] for n in nodes),
                maxMarkedP99Us=max(n["measured"]["markedUs"]["p99Us"] for n in nodes),
            )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--pack", type=Path, nargs=2, metavar=("WORK", "FIXTURE"))
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    if args.pack:
        pack(args.folder, *args.pack)
    result = dict(
        wan=archived(args.folder.parent / "wan-long"), local=local(args.folder)
    )
    result["totals"] = {key: totals(runs) for key, runs in result.items()}
    target = args.folder / "summary.json"
    if args.write:
        write(target, result)
    elif read(target) != result:
        raise ValueError("different fork timing summary")
    print("Verified fork timings, selected branches, block bodies and commitments.")
