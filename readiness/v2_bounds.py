"""Audit a preregistered paired, end-to-end node study. No pooled block trials."""

import argparse
from collections import defaultdict
from fractions import Fraction
import gzip
from hashlib import sha256
import json
from math import comb
from pathlib import Path
import re
from statistics import median

from allocation import build_info
from pilot_timings import upper_median
from qualification import check_plans
from qualification_host import check_coverage
from v2_replay import PIN, build_inputs, digest

LIMITS = dict(syncPercent=1, rssPercent=2, forgeNs=1_000_000, validationNs=1_000_000)
ARMS = ("stock", "candidate")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def fields(items):
    result = dict(items)
    require(len(items) == len(result), "duplicate JSON key")
    return result


def positive(n):
    require(type(n) is int and n > 0, "expected a positive integer")
    return n


def hashed(s):
    require(type(s) is str and re.fullmatch("[0-9a-f]{64}", s), "expected SHA-256")
    return s


def p99(readings, count):
    require(type(readings) is list and len(readings) == positive(count), "incomplete clock series")
    return sorted(map(positive, readings))[(99 * count - 1) // 100]


def measure(row, workload):
    start, stop = row["sync"]
    require(row["before"]["ns"] <= positive(start) < positive(stop) <= row["after"]["ns"],
            "synchronization outside trial")
    return dict(syncNs=stop - start, rssBytes=positive(row["peakRssBytes"]),
                forgeNs=p99(row["forgeNs"], workload["forged"]),
                validationNs=p99(row["validationNs"], workload["validated"]))


def effects(stock, candidate):
    def percent(k):
        return Fraction(100 * (candidate[k] - stock[k]), stock[k])

    return dict(syncPercent=percent("syncNs"), rssPercent=percent("rssBytes"),
                forgeNs=Fraction(candidate["forgeNs"] - stock["forgeNs"]),
                validationNs=Fraction(candidate["validationNs"] - stock["validationNs"]))


def bounds(deltas):
    require(deltas, "missing paired trials")
    result = {}
    for field, limit in LIMITS.items():
        values = [r[field] for r in deltas]
        record = upper_median(values)
        upper = record["upper"]
        result[field] = dict(**record, limit=limit, median=median(values),
                             observedMisses=sum(x >= limit for x in values),
                             belowLimit=upper is not None and upper < limit)
    return result


def design(probability, hosts=2, ceiling=256):
    """Illustrative per-metric power under independent paired effects."""
    require(isinstance(probability, Fraction) and 0 < probability < 1, "bad probability")
    q = 1 - probability
    step = 2 * positive(hosts)
    for n in range(step, ceiling + 1, step):
        rank = upper_median(range(n))["rank"]
        if not rank:
            continue
        power = sum(comb(n, k) * probability**k * q**(n-k) for k in range(rank, n+1))
        if power >= Fraction(95, 100):
            return dict(pairs=n, rank=rank, power=float(power))
    return None


def schedule(plan):
    """Balanced AB/BA order per host. Freeze the seed and study size before trial one."""
    require(plan["source"] == PIN and plan["hardware"] and plan["workloads"], "empty or wrong study")
    seed = bytes.fromhex(hashed(plan["seed"]))
    hashed(plan["pilot"])
    ids = set()
    for group, hardware in plan["hardware"].items():
        hosts = hardware["hosts"]
        require(group and type(hosts) is list and len(hosts) >= 2, "missing independent hosts")
        require(all(type(h) is str and h for h in hosts)
                and len(set(hosts)) == len(hosts) and not ids.intersection(hosts), "reused host")
        ids.update(hosts)
        for name, work in plan["workloads"].items():
            require(name and hashed(work["input"]), "workload identity")
            positive(work["forged"])
            positive(work["validated"])
            n = positive(work["pairsPerHost"][group])
            require(n % 2 == 0, "unbalanced pair count")
            for host in hosts:
                prefix = json.dumps([group, name, host], ensure_ascii=True).encode()
                key = sha256(seed + prefix).digest()
                order = sorted(range(n), key=lambda i: sha256(key + i.to_bytes(8, "big")).digest())
                flip = set(order[:n // 2])
                for i in range(n):
                    for arm in (ARMS[::-1] if i in flip else ARMS):
                        yield group, name, host, i, arm


def host_sensitivity(pairs):
    """One equally weighted median per host, retaining order effects for inspection."""
    grouped = defaultdict(list)
    for pair in pairs:
        grouped[pair["host"]].append(pair)
    hosts = []
    for host, trials in grouped.items():
        def middle(group):
            return {name: median([p["delta"][name] for p in group]) for name in LIMITS}

        by_order = {arm: middle([p for p in trials if p["first"] == arm]) for arm in ARMS}
        hosts.append(dict(host=host, pairs=len(trials), center=middle(trials), firstArm=by_order))
    return dict(hosts=hosts, boundsOnHostMedians=bounds([h["center"] for h in hosts]))


def evaluate(plan, records):
    require(set(plan["builds"]) == set(ARMS), "missing builds")
    binaries = {hashed(plan["builds"][key]["binary"]) for key in ARMS}
    require(len(binaries) == 2, "identical control")
    for build in plan["builds"].values():
        hashed(build["plan"])
    groups = defaultdict(list)
    previous = {}
    seen = set()
    pair = {}
    for key, row in zip(schedule(plan), records, strict=True):
        group, name, host, index, arm = key
        require(key == tuple(row["key"]) and type(row["key"][3]) is int, "changed order or identity")
        require(row["status"] == "ok" and row["build"] == plan["builds"][arm],
                "failed run or different build")
        work = plan["workloads"][name]
        require(row["input"] == work["input"], "different workload")
        receipt = hashed(row["receipt"])
        require(receipt not in seen, "duplicate run receipt")
        seen.add(receipt)
        a, b = row["before"], row["after"]
        check_coverage(row["monitor"], [(a, b)], False)
        profile = plan["hardware"][group]
        require(all(a["config"][k] == profile[k] for k in ("arch", "cpu", "kernel", "governors")),
                "changed hardware or kernel")
        if host in previous:
            require(previous[host]["ns"] < a["ns"] and previous[host]["config"] == a["config"]
                    and previous[host]["MemTotal"] == a["MemTotal"], "overlap or host changed")
        previous[host] = b
        pair[arm] = measure(row, work)
        if len(pair) == 2:
            groups[group, name].append(dict(host=host, index=index, first=next(iter(pair)), readings=pair,
                                           delta=effects(pair["stock"], pair["candidate"])))
            pair = {}
    require(groups and not pair, "incomplete study")
    results = []
    for (group, name), pairs in groups.items():
        metrics = bounds([p["delta"] for p in pairs])
        results.append(dict(hardware=group, workload=name, pairs=pairs, metrics=metrics,
                            hostSensitivity=host_sensitivity(pairs),
                            belowLimits=all(m["belowLimit"] for m in metrics.values())))
    return dict(strata=results, allBoundsBelowLimits=all(s["belowLimits"] for s in results))


def bind_builds(plan, stock, candidate):
    inputs = build_inputs(candidate, analyser=False)
    builds = dict(stock=stock, candidate=candidate)
    plans = {}
    for arm, directory in builds.items():
        path = directory / "honest.plan.json"
        identity = dict(binary=digest(directory / "honest"), plan=digest(path))
        require(plan["builds"][arm] == identity, "changed executable or build plan")
        plans[arm] = build_info(path)
    check_plans(plans, historical=False)
    return inputs


def link_replay(build, candidate, output, db, prep, config):
    """An archived summary alone is insufficient to bind a study to a replay."""
    from v2_replay import verify_mainnet

    raw = (output / "run.json").read_bytes()
    receipt = json.loads(raw, object_pairs_hook=fields)
    native = json.loads((prep / "native.json").read_bytes(), object_pairs_hook=fields)
    require(native == receipt["native"] and native["logSha256"] == digest(prep / "prepare.log")
            and native["configSha256"] == digest(config), "different replay preparation")
    files = ("honest", "honest.plan.json", "v2-analyser", "v2-analyser.plan.json")
    identities = {name: digest(candidate / name) for name in files}
    require(receipt["build"] == identities and receipt["inputs"] == build_inputs(candidate)
            and build == dict(binary=identities["honest"], plan=identities["honest.plan.json"]),
            "replay and paired study used different candidates")
    summary = (output / "summary.json").read_bytes()
    require(summary == verify_mainnet(output, db, receipt), "replay differs from raw observations")
    require(raw == (output / "run.json").read_bytes(), "replay receipt changed during audit")
    return sha256(summary).hexdigest()


def link_private(build, candidate, fork, relays):
    from election_fork import recheck as fork_record
    from v2_network import recheck as relay_record

    branches = fork_record(fork, candidate)
    network = relay_record(relays)
    require(branches["build"]["candidate"] == network["candidate"] == build
            and branches["cli"] == network["cli"], "different private node or CLI")
    return dict(fork=digest(fork / "summary.json"), relays=digest(relays / "summary.json"),
                outputs=network["outputs"], demandRows=network["demandRows"],
                blocksByEpoch=network["blocksByEpoch"], rollbackBlocks=branches["rollbackBlocks"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("sha256", help="independently retained digest of the preregistration")
    parser.add_argument("--audit", nargs=3, type=Path, metavar=("STOCK", "CANDIDATE", "JSONL_GZ"))
    parser.add_argument("--replay", nargs=4, type=Path, metavar=("OUTPUT", "DB", "PREP", "CONFIG"),
                        help="recompute and bind the study to a completed native v2 replay")
    parser.add_argument("--private", nargs=2, type=Path, metavar=("FORK", "RELAYS"),
                        help="recheck both private trials on the candidate under study")
    args = parser.parse_args()
    data = args.plan.read_bytes()
    require(sha256(data).hexdigest() == hashed(args.sha256), "changed preregistration")
    plan = json.loads(data, object_pairs_hook=fields)
    if not args.audit:
        require(args.replay is None and args.private is None, "link evidence with --audit")
        for key in schedule(plan):
            print(json.dumps(key))
        return
    stock, candidate, records = args.audit
    inputs = bind_builds(plan, stock, candidate)
    with gzip.open(records, "rt") as stream:
        result = evaluate(plan, (json.loads(line, object_pairs_hook=fields) for line in stream))
    result.update(plan=args.sha256, raw=digest(records), inputs=inputs, linkedReplay=None, linkedPrivate=None)
    if args.private:
        result["linkedPrivate"] = link_private(plan["builds"]["candidate"], candidate, *args.private)
    if args.replay:
        result["linkedReplay"] = link_replay(plan["builds"]["candidate"], candidate, *args.replay)
    print(json.dumps(result, default=str, indent=2))
    if not result["allBoundsBelowLimits"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
