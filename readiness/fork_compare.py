"""Check deterministic fork traces and compare per-process validation percentiles."""

import argparse
from collections import Counter
from pathlib import Path
from statistics import median

from fork_report import overlap
from fork_runner import design, check_environment
from fork_schedule import audit, plan
from readiness_report import percentile
from scheduled_report import bounds
from wan_report import load, read, write

MARKS = {
    "validate.tx",
    "validate.hit",
    "validate.miss",
    "validate.combine",
    "prepare.partial",
    "prepare.complete",
}


def candidates(trace, enabled, arrivals, *, marked=True, component="both"):
    if component not in ("both", "tx", "stake"):
        raise ValueError("unknown diagnostic component")
    active = enabled and marked
    tx = active and component != "stake"
    stake = active and component != "tx"
    gc = trace["gc"]
    if (
        not gc
        or any(b < a for a, b in gc)
        or any(x[1] > y[0] for x, y in zip(gc, gc[1:]))
    ):
        raise ValueError("invalid collection periods")
    starts = [a for a, b in gc]
    remaining = iter(trace["marks"])
    phases = iter(trace["phases"])
    span = next(phases, None)
    previous = -1

    def expect(kind, slot):
        nonlocal previous
        event = next(remaining, None)
        length = 3 if kind in ("submit", "done") else 5
        if (
            not event
            or len(event) != length
            or event[1:3] != [kind, slot]
            or event[0] < previous
        ):
            raise ValueError(f"unexpected trace at {kind} {slot}")
        previous = event[0]
        return event

    for slot, tip, kind in arrivals:
        submit = expect("submit", slot)[0]
        if kind == "waiting":
            expect("done", tip)
            continue
        push = [expect("push", slot)]
        if kind == "switch":
            push.append(expect("push", tip))
        changing = expect("changing", tip)
        change = expect("switch" if kind == "switch" else "extend", tip)
        valid = expect("valid", tip)
        done = expect("done", tip)[0]
        thread = [*push, changing, change, valid]
        if len({e[4] for e in thread}) != 1 or any(
            b[3] > a[3] for a, b in zip(thread, thread[1:])
        ):
            raise ValueError("incomparable thread counters")
        start = push[0][0]
        end = valid[0]
        if end <= push[-1][0]:
            raise ValueError("empty validation interval")
        totals = Counter()
        forced_slots = []
        for a, b in zip(push, [*push[1:], changing], strict=True):
            labels = Counter()
            last = a[0]
            while span and span[0] < b[0]:
                begin, finish, point, label = span
                if (
                    label not in MARKS | {"validate.ledger", "reward.force"}
                    or point != a[2]
                ):
                    raise ValueError("misplaced phase")
                if begin < last or not begin <= finish <= b[0]:
                    raise ValueError("phase crosses a push boundary")
                labels[label] += 1
                totals[label] += finish - begin
                if label in MARKS:
                    totals["markedGc"] += overlap(gc, starts, begin, finish)
                if label == "reward.force":
                    forced_slots.append(point)
                    totals["rewardGc"] += overlap(gc, starts, begin, finish)
                last = finish
                span = next(phases, None)
            if (
                labels["validate.ledger"] != marked
                or labels["reward.force"] > 1
                or labels["validate.tx"] != tx
                or labels["validate.combine"] != active
                or labels["validate.hit"] + labels["validate.miss"] != stake
                or labels["prepare.partial"] + labels["prepare.complete"] > int(stake)
            ):
                raise ValueError("missing or duplicate phase")
        yield dict(
            slot=slot,
            kind=kind,
            wholeNs=end - start,
            lastNs=end - push[-1][0],
            submitNs=done - submit,
            ledgerNs=totals["validate.ledger"],
            selectionNs=change[0] - changing[0],
            txNs=totals["validate.tx"],
            activeNs=totals["validate.hit"] + totals["validate.miss"],
            combineNs=totals["validate.combine"],
            prepareNs=totals["prepare.partial"] + totals["prepare.complete"],
            markedNs=sum(totals[k] for k in MARKS),
            markedGcNs=totals["markedGc"],
            forced=len(forced_slots),
            forcedSlots=forced_slots,
            rewardNs=totals["reward.force"],
            rewardGcNs=totals["rewardGc"],
            gcNs=overlap(gc, starts, start, end),
            threadBytes=push[0][3] - valid[3],
            selectionBytes=changing[3] - change[3],
        )
    if span is not None or next(remaining, None) is not None:
        raise ValueError("extra events")


def describe(data):
    result = dict(count=len(data))
    if data:
        for k in (
            "wholeNs",
            "lastNs",
            "submitNs",
            "ledgerNs",
            "markedNs",
            "selectionNs",
            "rewardNs",
            "gcNs",
            "threadBytes",
        ):
            xs = [r[k] for r in data]
            result[k] = dict(median=median(xs), p99=percentile(xs, 0.99), max=max(xs))
    return result


def summarize(trace, data, marked):
    all_rows = describe(data)
    slow = [r for r in data if r["wholeNs"] >= all_rows["wholeNs"]["p99"]]
    rewards = [r for r in data if r["forced"]]
    result = dict(
        all=all_rows,
        switch=describe([r for r in data if r["kind"] == "switch"]),
        extension=describe([r for r in data if r["kind"] == "extend"]),
        sibling=describe([r for r in data if r["kind"] == "sibling"]),
        withoutForced=describe([r for r in data if not r["forced"]]),
        forced=describe(rewards),
        forcedSlots=[s for r in rewards for s in r["forcedSlots"]],
        tail=dict(
            count=len(slow),
            switch=sum(r["kind"] == "switch" for r in slow),
            forced=sum(r["forced"] for r in slow),
            gcMs=sum(r["gcNs"] >= 10**6 for r in slow),
            gcMajority=sum(2 * r["gcNs"] > r["wholeNs"] for r in slow),
            markedMs=sum(r["markedNs"] >= 10**6 for r in slow),
        ),
        **{
            k: trace[k]
            for k in (
                "elapsedNs",
                "cpuSeconds",
                "peakRssBytes",
                "allocatedBytes",
                "residencyBytes",
            )
        },
        **{
            k: sum(r[k] for r in data)
            for k in (
                "threadBytes",
                "selectionBytes",
                "wholeNs",
                "gcNs",
                "markedNs",
                "markedGcNs",
                "rewardNs",
                "rewardGcNs",
            )
        },
    )

    if not marked:
        for label in (
            "all",
            "switch",
            "extension",
            "sibling",
            "forced",
            "withoutForced",
        ):
            for key in ("ledgerNs", "markedNs"):
                result[label].pop(key, None)
        del result["markedNs"], result["markedGcNs"], result["tail"]["markedMs"]
    return result


def paired(runs):
    def features(r):
        return dict(
            **{
                k: r["all"][k]["p99"]
                for k in (
                    "wholeNs",
                    "lastNs",
                    "markedNs",
                    "selectionNs",
                    "ledgerNs",
                    "gcNs",
                )
                if k in r["all"]
            },
            **{
                k + "Ns": r[k]["wholeNs"]["p99"]
                for k in ("switch", "extension", "withoutForced")
            },
            **{
                k: r[k]
                for k in (
                    "threadBytes",
                    "selectionBytes",
                    "allocatedBytes",
                    "peakRssBytes",
                    "residencyBytes",
                    "elapsedNs",
                )
            },
        )

    pairs = []
    for i in range(6):
        base = features(runs[f"{i}-off"])
        pair = {}
        for mode in ("repeat", "on"):
            other = features(runs[f"{i}-{mode}"])
            pair[mode] = {
                k: other[k] - v if k.endswith("Ns") else (other[k] / v - 1) * 100
                for k, v in base.items()
            }
        pairs.append(pair)
    ranges = {
        mode: {k: bounds([p[mode][k] for p in pairs]) for k in pairs[0][mode]}
        for mode in ("repeat", "on")
    }
    return pairs, ranges


def series(folder, inputs, marked, environment, stop):
    runs = {}
    builds = set()
    samples = {}
    counters = ("swapIn", "swapOut", "throttled", "throttledUs")
    for name, mode in design():
        trace = load(folder / f"{name}.json.gz")
        if (trace["mode"], trace["name"], trace["schedule"]) != (
            mode,
            name,
            inputs[mode]["schedule"],
        ):
            raise ValueError("different arrivals or mode")
        before, after = trace["before"], trace["after"]
        check_environment(before)
        check_environment(after)
        if (
            trace["os"] != "Linux"
            or trace["startedNs"] <= stop
            or trace["elapsedNs"] <= 0
        ):
            raise ValueError("invalid environment or order")
        stop = trace["startedNs"] + trace["elapsedNs"]
        builds.add(trace["build"])
        for observation in (before, after):
            conditions = dict(
                os=trace["os"],
                arch=trace["arch"],
                kernel=trace["kernel"],
                **{k: v for k, v in observation.items() if k not in counters},
            )
            if not environment:
                environment.update(conditions)
            if conditions != environment:
                raise ValueError("execution conditions changed")
        delta = {k: after[k] - before[k] for k in counters}
        if min(delta.values()) < 0:
            raise ValueError("decreasing host counters")
        data = list(candidates(trace, mode == "on", plan(), marked=marked))
        runs[name] = dict(activity=delta, **summarize(trace, data, marked))
        if marked and mode == "on":
            samples[name] = {
                slot: phase
                for _, _, slot, phase in trace["phases"]
                if phase.startswith("prepare.")
            }
        elif not marked:
            samples[name] = {
                r["slot"]: r["threadBytes"]
                for r in data
                if r["kind"] == "sibling" or r["slot"] == 0
            }
        if runs[name]["forcedSlots"] != [5628, 19614, 33642]:
            raise ValueError("changed reward completion schedule")
    if len(builds) != 1:
        raise ValueError("changed execution conditions")
    pairs, ranges = paired(runs)
    return (
        dict(binary=builds.pop(), runs=runs, paired=pairs, ranges=ranges),
        stop,
        samples,
    )


def allocation_groups(preparation, samples):
    # Only the marked binary reports preparation. Require agreement across
    # repetitions before using slot numbers to group the reduced traces.
    steps = preparation["0-on"]
    if any(other != steps for other in preparation.values()):
        raise ValueError("different stake preparation schedules")
    slots = samples["0-off"].keys()
    if any(other.keys() != slots for other in samples.values()):
        raise ValueError("different allocation samples")

    def group(points):
        result = dict(count=len(points))
        for label in ("on", "repeat"):
            differences = [
                median(
                    samples[f"{i}-{label}"][s] - samples[f"{i}-off"][s]
                    for i in range(6)
                )
                for s in points
            ]
            if differences:
                result[label] = bounds(differences)
        return result

    siblings = slots - {0}
    return dict(
        steps=dict(Counter(steps.values())),
        cold=group([0]),
        siblingWithPreparation=group(siblings & steps.keys()),
        siblingWithoutPreparation=group(siblings - steps.keys()),
    )


def report(folder):
    inputs = audit(folder)
    environment = {}
    marked, stop, preparation = series(folder / "marked", inputs, True, environment, 0)
    reduced, _, samples = series(folder / "reduced", inputs, False, environment, stop)
    if marked["binary"] == reduced["binary"]:
        raise ValueError("unexpected identical builds")
    return dict(
        inputs=inputs,
        environment=environment,
        marked=marked,
        reduced=reduced,
        exploratoryThreadBytes=allocation_groups(preparation, samples),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--write", action="store_true")
    args = p.parse_args()
    measurements = report(args.folder)
    dest = args.folder / "summary.json"
    if args.write:
        write(dest, measurements)
    elif read(dest) != measurements:
        raise ValueError("different replay results")
    print("Verified both schedules, branch switches, phase intervals and comparisons.")
