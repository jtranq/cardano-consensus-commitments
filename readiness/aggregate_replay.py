"""Compare full Conway replay with and without per-block exports."""

import argparse
from hashlib import sha256
from itertools import groupby
import json
from pathlib import Path
import re
import time
from tempfile import TemporaryDirectory

from allocation_mainnet import reference
from archive import audit, FIRST, END, RECORD
from long_sync import encode, read_cbor
from pair_input import MAGIC, combine, h
from qualification import builds, check_plans, verify_binaries
from qualification_host import boundary, verify, check_coverage
from qualification_replay import BLOCKS, collect_pass, check_pass
from readiness_report import ZERO, change, process
from replay_mainnet import replay, INITIAL, FINAL, START
from replay_memory import counters, heap_series, process_summary, runtime, verify_heap
from stake import snapshot
from vectors import u64

EXPECTED = {
    "D": "7cae545159aa886b01c4d6645c5f0d752753fffde5e30a3061e81fa291ec0b4d",
    "E": "4e09081950ca96269059b8e43add922d84e4dabd7e359295d0cd5e28bc78d6bb",
}

# Compare both modes in the same executable. The second pair keeps the
# original CSV, pool and sample exports to measure instrumentation cost.
PAIRS = (("quiet", "DE"), ("records", "ED"), ("quiet", "ED"), ("quiet", "DE"))


def schedule():
    for index, (mode, order) in enumerate(PAIRS):
        for arm in order:
            yield f"{index}-{mode}-{arm}", mode, arm


def fold_inputs(work):
    """Bind the compact audit fold to the independent per-epoch root digests."""
    enabled = disabled = ZERO
    for meta in reference():
        folder = work / "trace" / meta["epoch"]
        stake = bytes.fromhex(meta["stakeRoot"])
        sequence = sha256()
        with (folder / "blocks.bin").open("rb") as events, (folder / "roots.bin").open(
            "rb"
        ) as roots:
            for _ in range(int(meta["blocks"])):
                slot, epoch, n = RECORD.unpack(events.read(RECORD.size))
                tx = roots.read(32)
                if (
                    epoch != int(meta["epoch"])
                    or len(tx) != 32
                    or len(events.read(32 * n)) != 32 * n
                ):
                    raise ValueError("unexpected mainnet input")
                root = combine(MAGIC, slot, epoch, tx, stake)
                word = u64(slot)
                sequence.update(word + root)
                enabled = h(enabled + word + root)
                disabled = h(disabled + word + ZERO)
            if (
                events.read(1)
                or roots.read(1)
                or sequence.hexdigest() != meta["sequenceSha256"]
            ):
                raise ValueError("reference sequence mismatch")
    return {"D": disabled.hex(), "E": enabled.hex()}


def receipt(log, arm):
    lines = re.findall(r"^aggregate_blocks=(\d+) digest=([0-9a-f]{64})$", log, re.M)
    if lines != [(str(BLOCKS), EXPECTED[arm])]:
        raise ValueError("missing or changed replay checksum")


def collect(folder, upstream, candidate, work, deadline):
    verify([boundary()], replay=True)
    bins = builds(folder, "replay", upstream, candidate)
    epochs = audit(work, FIRST, END)
    if (
        epochs[0]["ancestor"] != INITIAL
        or epochs[-1]["tip"] != FINAL
        or sum(e["blocks"] for e in epochs) != BLOCKS
        or fold_inputs(work) != EXPECTED
    ):
        raise ValueError("wrong mainnet archive")
    initial = snapshot(work / "full/db/ledger" / str(START) / "state", FIRST - 1)[FIRST]
    raw = folder / "raw"
    raw.mkdir()
    for count, (name, mode, arm) in enumerate(schedule(), 1):
        verify_binaries(folder, bins)
        prefix = raw / name
        before = boundary()
        verify([before], replay=True)
        marker = folder / "active"
        marker.with_suffix(".tmp").write_text(name)
        marker.with_suffix(".tmp").replace(marker)
        try:
            replay(
                bins["candidate"],
                work,
                prefix,
                arm == "E",
                BLOCKS,
                encoder=arm == "E",
                aggregate=mode == "quiet",
                memory_factor="2",
                timeout=int(deadline - time.time()),
            )
        finally:
            marker.unlink()
        after = boundary()
        log = prefix.with_suffix(".log")
        text = counters(log)
        row = dict(
            name=name,
            arm=arm,
            mode=mode,
            before=before,
            after=after,
            heap=heap_series(prefix.with_suffix(".eventlog")),
        )
        if mode == "quiet":
            raw_log = log.read_text()
            receipt(raw_log, arm)
            text += (
                next(
                    s for s in raw_log.splitlines() if s.startswith("aggregate_blocks=")
                )
                + "\n"
            )
            row["metrics"] = process(log, common_clock=True)
        else:
            collect_pass(row, prefix, work, epochs, arm, initial)
        row["log"] = text
        encode(folder / (name + ".cbor.gz"), row)
        checkpoint(folder, count, after["ns"])
        print(name, row["metrics"], flush=True)
        verify([before, after])
        verify_binaries(folder, bins)


def complete_lines(path):
    # The monitor writes concurrently. Ignore only the last unfinished line.
    with path.open("rb") as stream:
        return [json.loads(line) for line in stream if line.endswith(b"\n")]


def checkpoint(folder, count, stop_ns):
    """Publish the completed prefix for retrieval before a disposable VM expires."""
    root = folder / "checkpoints"
    root.mkdir(exist_ok=True)
    staged = root / f".{count}"
    staged.mkdir()
    for filename in ["plans.cbor.gz", "trial.json"] + [
        name + ".cbor.gz" for name, _, _ in list(schedule())[:count]
    ]:
        (staged / filename).hardlink_to(folder / filename)
    # Measurement has stopped. Include the first host sample after this pass.
    deadline = time.monotonic() + 6
    while True:
        monitor = complete_lines(folder / "monitor.jsonl")
        if monitor and monitor[-1]["ns"] >= stop_ns:
            break
        if time.monotonic() >= deadline:
            raise RuntimeError("no host observation after the completed replay")
        time.sleep(0.25)
    encode(staged / "monitor.cbor.gz", monitor)
    encode(staged / "process.cbor.gz", complete_lines(folder / "process.jsonl"))
    (staged / "count").write_text(str(count) + "\n")
    (staged / "SHA256SUMS").write_text(
        "".join(
            f"{sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
            for p in sorted(staged.iterdir())
        )
    )
    staged.rename(root / str(count))


def check_snapshot(folder):
    count = int((folder / "count").read_text())
    if not 1 <= count <= len(list(schedule())):
        raise ValueError("invalid checkpoint length")
    names = [
        "count",
        "plans.cbor.gz",
        "trial.json",
        "monitor.cbor.gz",
        "process.cbor.gz",
    ]
    names.extend(name + ".cbor.gz" for name, _, _ in list(schedule())[:count])
    if {p.name for p in folder.iterdir()} != {*names, "SHA256SUMS"}:
        raise ValueError("missing or unexpected checkpoint file")
    actual = "".join(
        f"{sha256((folder / name).read_bytes()).hexdigest()}  {name}\n"
        for name in sorted(names)
    )
    if actual != (folder / "SHA256SUMS").read_text():
        raise ValueError("checkpoint checksum mismatch")
    return count


def compare(a, b):
    return {
        k: change(a[k], b[k])
        for k in ("peakRss", "allocatedBytes", "replayNs", "maximumResidency")
    }


def interrupted(record):
    """Recalculate the surviving observations without certifying a complete pass."""
    rows = record["processes"]
    names = [n for n, _, _ in schedule()]
    if (
        [r["name"] for r in rows] != names[:-1]
        or record["interruptedAfterStart"] != names[-1]
        or record["observedDigests"] != {f"0-quiet-{k}": v for k, v in EXPECTED.items()}
    ):
        raise ValueError("changed partial run order or digest")
    for row in rows:
        if not 0 < row["replayNs"] < row["processSeconds"] * 1e9 or not (
            0 < row["peakRss"] < row["allocatedBytes"]
            and 0 < row["maximumResidency"] < row["allocatedBytes"]
        ):
            raise ValueError("inconsistent process counters")
    observed = {r["name"]: r for r in rows}
    controls = [v["peakRss"] for k, v in observed.items() if k.endswith("quiet-D")]
    return dict(
        status="incomplete",
        pairsPct={
            f"{i}-{mode}": compare(observed[f"{i}-{mode}-E"], observed[f"{i}-{mode}-D"])
            for i, (mode, _) in enumerate(PAIRS[:-1])
        },
        unpaired=names[-2],
        quietControlPeakSpreadPct=change(max(controls), min(controls)),
    )


def report(folder, export=False, *, count=None):
    scheduled = list(schedule())[:count]
    check_plans(read_cbor(folder, "plans"), True)
    trial = json.loads((folder / "trial.json").read_text())
    hashes = trial["binaries"]
    if (
        trial["workload"] != "replay"
        or set(hashes) != {"stock", "candidate"}
        or len(set(hashes.values())) != 2
        or not all(re.fullmatch("[0-9a-f]{64}", s) for s in hashes.values())
    ):
        raise ValueError("wrong binaries")
    if export:
        for k in ("process", "monitor"):
            encode(
                folder / (k + ".cbor.gz"),
                [
                    json.loads(s)
                    for s in (folder / (k + ".jsonl")).read_text().splitlines()
                ],
            )
    samples = read_cbor(folder, "process")
    monitor = read_cbor(folder, "monitor")
    if [k for k, _ in groupby(samples, key=lambda r: r["name"])] != [
        n for n, _, _ in scheduled
    ]:
        raise ValueError("wrong process order")
    ref = reference()
    starts = [int(x["firstSlot"]) for x in ref]
    pools, runs, bounds = set(), {}, []
    for name, mode, arm in scheduled:
        r = read_cbor(folder, name)
        if (r["name"], r["mode"], r["arm"]) != (name, mode, arm):
            raise ValueError("incorrect mode")
        if mode == "quiet":
            receipt(r["log"], arm)
            with TemporaryDirectory() as temp:
                path = Path(temp) / "process.log"
                path.write_text(r["log"])
                metrics = process(path, common_clock=True)
            if (
                metrics != r["metrics"]
                or not 0 < metrics["replayNs"] <= r["after"]["ns"] - r["before"]["ns"]
            ):
                raise ValueError("invalid process measurements")
        else:
            metrics = check_pass(r, arm, ref, pools)
        stats = runtime(r["log"])
        verify_heap(r, metrics, stats)
        mem = process_summary(
            [x for x in samples if x["name"] == name],
            r,
            metrics,
            starts if mode == "records" else None,
        )
        bounds.append((r["before"], r["after"]))
        runs[name] = dict(**metrics, **stats, **mem)
    if len(pools) != int(any(m == "records" for _, m, _ in scheduled)):
        raise ValueError("different pool inputs")
    pairs = [
        compare(runs[f"{i}-{m}-E"], runs[f"{i}-{m}-D"])
        for i, (m, _) in enumerate(PAIRS[: len(scheduled) // 2])
    ]
    return dict(
        host=monitor[0]["config"],
        environment=check_coverage(monitor, bounds, True),
        runs=runs,
        pairs=pairs,
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    modes = cli.add_mutually_exclusive_group()
    modes.add_argument(
        "--run", nargs=3, type=Path, metavar=("UPSTREAM", "CANDIDATE", "DATA")
    )
    modes.add_argument("--export", action="store_true")
    modes.add_argument(
        "--checkpoint",
        action="store_true",
        help="verify an incremental archive separately from the final report",
    )
    modes.add_argument(
        "--observations",
        action="store_true",
        help="arithmetic only for the interrupted pilot",
    )
    modes.add_argument("--reference", type=Path, metavar="DATA")
    cli.add_argument("--deadline", type=int)
    args = cli.parse_args()
    if args.checkpoint:
        count = check_snapshot(args.folder)
        result = report(args.folder, count=count)
        print(
            "Checkpoint only.",
            count,
            "passes,",
            len(result["pairs"]),
            "complete pairs.",
        )
    elif args.observations:
        result = interrupted(
            json.loads((args.folder / "observations.json").read_text())
        )
        if result != json.loads((args.folder / "partial.json").read_text()):
            raise ValueError("changed arithmetic in the interrupted pilot")
        print(
            "Recomputed three pairs and one unpaired control from transcribed counters. Raw traces unavailable."
        )
    elif args.run:
        if not args.deadline:
            cli.error("set a Unix timestamp for the deadline")
        collect(args.folder.resolve(), *(p.resolve() for p in args.run), args.deadline)
    else:
        if args.reference and fold_inputs(args.reference) != EXPECTED:
            raise ValueError("mainnet audit fold changed")
        result = report(args.folder, args.export)
        path = args.folder / "summary.json"
        if args.export:
            path.write_text(json.dumps(result, indent=2) + "\n")
        elif json.loads(path.read_text()) != result:
            raise ValueError("changed replay summary")
        print("Verified", len(result["runs"]), "full historical replays")
