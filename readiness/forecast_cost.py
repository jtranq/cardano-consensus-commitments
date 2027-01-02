"""Isolate the CIP v2 PoolDistr computation with identical native maps and digest primitives."""

import argparse
from base64 import b64encode
from collections import defaultdict
from fractions import Fraction
from hashlib import sha256
from itertools import permutations
import json
from pathlib import Path
import platform
from statistics import median
from struct import Struct, pack
import subprocess

import cbor2
import zstandard

import native_history as history
from v2_replay import ROOT, PIN, digest, build_inputs
from v2_history import require

SOURCE = ROOT / "readiness/forecast"
OUT = ROOT / "results/qualification/forecast"
BASE = ROOT / "devnet/v2/Commitment.hs"
NAMES = ("reference", "concatOnly", "carry", "concatParents", "packed")
ORDERS = tuple(permutations(range(len(NAMES))))
EPOCHS = tuple(range(639, 671))
RTS = ["+RTS", "-N1", "-T", "-A4m", "-RTS"]
LARGE = ["+RTS", "-N1", "-T", "-A32m", "-RTS"]
CONTROLS = {"same-4": (False, RTS), "rotate-4": (True, RTS),
            "rotate-32": (True, LARGE), "same-32": (False, LARGE)}
RECORD = Struct(">IIQQIIQ32s")


def sources():
    require(digest(BASE) == PIN, "different release distribution")
    raw = BASE.read_bytes()
    function = raw[raw.index(b"distribution ::"):raw.index(b"\n-- Only the next")]
    before = br'C.hashBytes ("\x11" <> l <> r)'
    after = br'C.hashBytes (B.concat ["\x11", l, r])'
    require(function.count(before) == 1, "missing parent expression")
    variant = function.replace(b"distribution", b"concatOnly").replace(before, after)
    files = {k: (SOURCE/k).read_bytes() for k in ("Main.hs", "Carry.hs", "forecast-cost.cabal")}
    files["Reference.hs"] = (SOURCE/"Reference.in").read_bytes() + b"\n" + function + b"\n" + variant
    return files


def materialize(build):
    directory = build / "forecast-cost-source"
    directory.mkdir()
    for name, value in sources().items():
        (directory / name).write_bytes(value)


def generated():
    """Canonical test maps cover odd tails, carry chains, zero stake and integer widths."""
    sizes = list(range(131)) + [2**p+d for p in range(8, 13) for d in (-1, 0, 1)]
    for size in sizes:
        table = {}
        for i in range(size):
            pool = sha256(b"pool" + pack(">I", i)).digest()[:28]
            stake = 0 if size == 19 else (1 if size == 1 else (2**(i % 41) - 1))
            table[pool] = stake, sha256(b"vrf" + pool).digest()
        denominator = max(1, sum(a for a, _ in table.values()))
        raw = cbor2.dumps([{p:[Fraction(a, denominator), a, v] for p, (a,v) in sorted(table.items())},
                           denominator])
        yield raw, history.root(table)


def schedule(rotate=False):
    """All 120 orders on each map. Rotate both table order and starting treatment."""
    for rnd in range(len(ORDERS)):
        groups = []
        for j in range(len(EPOCHS)):
            index = (j + rnd) % len(EPOCHS)
            groups.append([(index, arm) for arm in ORDERS[(rnd + 7*index) % len(ORDERS)]])
        for group in (zip(*groups, strict=True) if rotate else groups):
            yield from group


def corpus(rotate=False):
    pairs, _, _, report = history.prepare()
    require(report == json.loads(history.RESULT.read_bytes()) and report["maps"] == len(EPOCHS),
            "changed historical maps")
    originals = [(raw, history.root(history.decode(raw))) for raw, _ in pairs]
    changes = [(raw, history.root(history.decode(raw))) for _, raw in pairs if raw]
    require(len(changes) == 4, "missing key replacements")
    tables = originals + changes + list(generated())
    body = bytearray(pack(">I", len(tables)))
    for raw, root in tables:
        body.extend(root + pack(">I", len(raw)) + raw)
    plan = list(schedule(rotate))
    body.extend(pack(">I", len(plan)))
    for index, arm in plan:
        body.extend(pack(">II", index, arm))
    return bytes(body), [root for _, root in originals], dict(
        historical=len(originals), altered=len(changes), generated=len(tables)-len(pairs)-len(changes),
        historicalRows=report["rows"], comparisons=len(tables)*len(NAMES),
        measurements=len(plan), inputSha256=sha256(body).hexdigest())


def point(data):
    v = sorted(data)
    return dict(median=median(v), p99=v[(99*len(v)-1)//100], maximum=v[-1])


def summarize(raw, roots, plan=None):
    """Recheck each digest and order before computing any timing summaries."""
    samples = defaultdict(list)
    by_table = defaultdict(lambda: defaultdict(list))
    for expected, row in zip(schedule() if plan is None else plan, RECORD.iter_unpack(raw), strict=True):
        i, arm, ns, allocated, gc, major, gc_elapsed, root = row
        require((i, arm) == expected and root == roots[i], "different method, table or root")
        require(ns > 0 and allocated > 0 and gc >= major and (gc > 0 or gc_elapsed == 0),
                "missing clock, allocation or collection")
        samples[arm].append((ns, allocated, gc, major, gc_elapsed))
        by_table[i][arm].append(ns)
    require(len(samples) == len(NAMES) and len(by_table) == len(roots), "incomplete measurements")
    summaries = {}
    for arm, label in enumerate(NAMES):
        rows = samples[arm]
        times, allocated, gc, major, elapsed = zip(*rows)
        clean = [r[0] for r in rows if not r[2]]
        deltas = [median(m[arm]) - median(m[0]) for m in by_table.values()]
        summaries[label] = dict(count=len(rows), ns=point(times), allocatedBytes=point(allocated),
                                callsWithGc=len(rows)-len(clean), collections=sum(gc), major=sum(major),
                                gcElapsedNs=sum(elapsed), noCollectionNs=point(clean) if clean else None,
                                epochMedianDeltaNs=deltas, fasterMaps=sum(d < 0 for d in deltas))
    return summaries


def comparisons(raw):
    """Compare methods on the same epoch in the same round after summarize has checked the data."""
    rounds = []
    positions = defaultdict(lambda: defaultdict(list))
    # Within each epoch the five calls remain in the same order, even
    # when other epochs intervene. The exact schedule is checked separately.
    by_epoch = defaultdict(list)
    for row in RECORD.iter_unpack(raw):
        by_epoch[row[0]].append(row)
    rows = (row for epoch in by_epoch.values() for row in epoch)
    for group in zip(*[rows]*len(NAMES), strict=True):
        require(len({r[0] for r in group}) == 1 and sorted(r[1] for r in group) == list(range(len(NAMES))),
                "unmatched methods")
        rounds.append({r[1]:(pos, r[2]) for pos, r in enumerate(group)})
        for pos, r in enumerate(group):
            positions[r[1]][pos].append(r[2])

    result = {}
    # Separate traversal, parent and leaf effects as well as each change from baseline.
    for arm, base in ((1,0), (2,0), (3,0), (4,0), (3,1), (3,2), (4,3)):
        earlier, later = [], []
        for group in rounds:
            i, duration = group[arm]
            j, control = group[base]
            (earlier if i < j else later).append(duration - control)
        require(earlier and len(earlier) == len(later), "unbalanced order")
        by_position = [median(positions[arm][i])-median(positions[base][i]) for i in range(len(NAMES))]
        result[NAMES[arm] + " minus " + NAMES[base]] = dict(
            pairs=len(rounds), faster=sum(d < 0 for d in earlier + later),
            pairedMedianNs=median(earlier + later), earlierMedianNs=median(earlier),
            laterMedianNs=median(later), positionMedianDeltaNs=by_position)
    return result


def hashes():
    return {name: sha256(raw).hexdigest() for name, raw in sources().items()}


def release():
    combined = json.loads((OUT.parent / "combined.json").read_bytes())
    return combined["manifest"]["tools"]["build"]["candidate"]


def identities(build):
    from allocation import build_info

    folder = build / "forecast-cost-source"
    require(all((folder/name).read_bytes() == raw for name, raw in sources().items()),
            "changed generated sources")
    build_inputs(build, analyser=False)
    candidate = dict(binary=digest(build / "honest"), plan=digest(build / "honest.plan.json"))
    require(candidate == release(), "different reference build")
    original = build_info(build / "honest.plan.json")
    diagnostic = build_info(build / "forecast-cost.plan.json")
    names = {"cardano-ledger-core", "cardano-ledger-binary", "cardano-crypto-class",
             "cardano-commitment-poc", "bytestring", "containers", "base"}
    def dependencies(plan):
        # Pre-installed packages such as base can omit component-name.
        return [p for p in plan["packages"] if p[0] in names and p[2] in ("", "lib")]
    deps = dependencies(original)
    require(original["toolchain"] == diagnostic["toolchain"] and dependencies(diagnostic) == deps
            and {p[0] for p in deps} == names, "different toolchain, libraries or flags")
    return dict(candidate=candidate, binary=digest(build / "forecast-cost"),
                plan=digest(build / "forecast-cost.plan.json"), libraries=deps, toolchain=original["toolchain"])


def record(build, folder, body, roots, inputs, label=""):
    rotate, rts = CONTROLS[label] if label else (False, RTS)
    identity = identities(build)
    command = [str((build / "forecast-cost").resolve()), *rts]
    damaged = bytearray(body)
    damaged[4] ^= 1
    bad = subprocess.run(command, input=damaged, capture_output=True, timeout=120)
    require(bad.returncode != 0 and not bad.stdout and b"forecast preflight mismatch" in bad.stderr,
            "expected rejection of a changed root: " + bad.stderr[-480:].decode(errors="replace"))
    raw = subprocess.check_output(command, input=body, timeout=300)
    require(identities(build) == identity, "diagnostic changed")
    results = summarize(raw, roots, schedule(rotate))
    folder.mkdir()
    (folder/"timings.bin.zst").write_bytes(zstandard.ZstdCompressor(level=6).compress(raw))
    cpu = next((s.split(":", 1)[1].strip() for s in Path("/proc/cpuinfo").read_text().splitlines()
                if s.startswith("model name")), None)
    summary = dict(build=identity, source=PIN, benchmark=hashes(), rts=rts, rejectedWrongRoot=True,
                   host=dict(kernel=platform.release(), cpu=cpu, arch=platform.machine()),
                   inputs=inputs, seriesSha256=sha256(raw).hexdigest(), results=results)
    (folder/"summary.json").write_text(json.dumps(summary, indent=2)+"\n")
    # Preserve exact inputs to the report in the job log in addition to the temporary ZIP.
    for name in ("timings.bin.zst", "summary.json"):
        value = b64encode((folder/name).read_bytes()).decode()
        for i in range(0,len(value),2048):
            print("Forecast data", str(Path(label)/name), i, value[i:i+2048])


def check(folder, roots, inputs, label=""):
    rotate, rts = CONTROLS[label] if label else (False, RTS)
    summary = json.loads((folder/"summary.json").read_bytes())
    raw = zstandard.ZstdDecompressor().decompress((folder/"timings.bin.zst").read_bytes())
    require(summary["source"] == PIN and summary["benchmark"] == hashes()
            and summary["rts"] == rts and summary["rejectedWrongRoot"] is True
            and summary["build"]["candidate"] == release() and summary["inputs"] == inputs
            and summary["seriesSha256"] == sha256(raw).hexdigest(), "changed experiment")
    require(summary["results"] == summarize(raw, roots, schedule(rotate)), "changed timing result")
    if folder.resolve() == OUT.resolve():
        receipt = json.loads((OUT/"evidence.json").read_bytes())
        require(receipt["conclusion"] == "success"
                and receipt["summarySha256"] == digest(folder/"summary.json")
                and receipt["seriesSha256"] == digest(folder/"timings.bin.zst"),
                "different measurement files")
    print("Forecast receipts", label or "original", digest(folder/"summary.json"), digest(folder/"timings.bin.zst"))
    for name, r in summary["results"].items():
        print(name, "median ns", r["ns"]["median"], "p99 ns", r["ns"]["p99"],
              "median bytes", r["allocatedBytes"]["median"], "faster maps", r["fasterMaps"])
    for name, stats in comparisons(raw).items():
        print(name, json.dumps(stats))
    return summary


def controls(folder, build=None):
    if build:
        folder.mkdir()
    baseline = json.loads((OUT/"summary.json").read_bytes())
    cases = {rotate: corpus(rotate) for rotate in (False, True)}
    reports = {}
    for label, (rotate, _) in CONTROLS.items():
        body, roots, inputs = cases[rotate]
        path = folder/label
        if build:
            record(build, path, body, roots, inputs, label)
        report = check(path, roots, inputs, label)
        require(report["build"] == baseline["build"], "diagnostic build differs from first study")
        require(not reports or report["host"] == reports["same-4"]["host"], "different control host")
        reports[label] = report
    if folder.resolve() == (OUT/"controls").resolve():
        receipt = json.loads((folder/"evidence.json").read_bytes())
        files = {label+"/"+name: digest(folder/label/name) for label in CONTROLS
                 for name in ("summary.json", "timings.bin.zst")}
        require(receipt["conclusion"] == "success" and receipt["files"] == files,
                "different control files")
    return reports


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?")
    parser.add_argument("--controls", action="store_true", help="cross map reuse with nursery size")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--sources", type=Path, help="generate package in a dedicated v2 build")
    mode.add_argument("--run", type=Path, help="run forecast-cost from that build")
    args = parser.parse_args()
    if args.sources:
        materialize(args.sources)
    elif args.controls:
        controls(args.folder or OUT/"controls", args.run)
    else:
        args.folder = args.folder or OUT
        data, expected, metadata = corpus()
        if args.run:
            record(args.run, args.folder, data, expected, metadata)
        check(args.folder, expected, metadata)
