"""Pair an unchanged analyser with the historical commitment adapter."""

from array import array
import csv
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import re
import struct
import time

from allocation_mainnet import reference
from archive import audit, FIRST, END, RECORD
from linux_trial import digest
from long_sync import encode, read_cbor
from pilot import verify_smoke
from pilot_timings import effects
from qualification_host import boundary, verify
from readiness_report import SAMPLE, checks, compare, inputs, percentile, process
from replay_mainnet import INITIAL, FINAL, START, replay
from stake import snapshot

ARMS = {"U": "upstream", "D": "off", "E": "on"}
ROUNDS = ("DEU", "UDE", "UED", "EUD", "EDU", "DUE")
BLOCKS = 638103
# SHA-256 over the ordered >QQI slot, epoch, transaction-count records
# from the independently decoded immutable archive.
ORDER_DIGEST = "91afd4df5bcb302e90922c71b8a130aa5d7902b868388fc31c6e4097a50a5c3e"
CLOCK = struct.Struct(">IQ")
PAIRS = ("EU", "ED", "DU")


def order():
    for tag, arm in [("upstream", "U"), ("original", "E"), ("root", "E"), ("off", "D")]:
        yield "warmup-" + tag, arm
    for i, permutation in enumerate(ROUNDS):
        for arm in permutation:
            yield f"{i}-{ARMS[arm]}", arm


def retained_log(path):
    # Keep process counters and the common analyser clock, omitting local paths.
    log = []
    for line in path.read_text().splitlines():
        if "Started BenchmarkLedgerOps" in line:
            line = re.sub(r'\(Just ".*"\)', '(Just "run.csv")', line)
        if re.search(
            r"Started BenchmarkLedgerOps|s\] Done|ImmutableDB tip:|^replay_ns=|^process_seconds=| bytes allocated in the heap| bytes maximum residency|Maximum resident set size",
            line,
        ):
            log.append(line.strip())
    return "\n".join(log) + "\n"


def export_clocks(prefix, arm, work, epochs):
    clocks = bytearray()
    sequence = sha256()
    with prefix.with_suffix(".csv").open() as f:
        reader = csv.reader(f, delimiter="\t")
        fields = [s.strip() for s in next(reader)]
        slot, total, size = (
            fields.index(k) for k in ("slot", "totalTime", "blockBytes")
        )
        raw = prefix.with_suffix(".samples").read_bytes() if arm != "U" else None
        offset = 0
        for meta in epochs:
            block_bytes = transactions = 0
            with (work / "trace" / str(meta["epoch"]) / "blocks.bin").open(
                "rb"
            ) as stream:
                for _ in range(meta["blocks"]):
                    row = next(reader)
                    header = stream.read(RECORD.size)
                    point, epoch, n = RECORD.unpack(header)
                    if (point, epoch, n) != (
                        int(row[slot]),
                        meta["epoch"],
                        int(row[size + 1]),
                    ) or len(stream.read(32 * n)) != 32 * n:
                        raise ValueError("wrong input block")
                    block_bytes += int(row[size])
                    transactions += n
                    sequence.update(header)
                    hook = 0
                    if raw is not None:
                        s, e, hook, *_ = SAMPLE.unpack_from(raw, offset)
                        if (s, e) != (point, epoch):
                            raise ValueError("wrong sample order")
                        offset += SAMPLE.size
                    clocks.extend(CLOCK.pack(int(row[total]), hook))
                if stream.read(1) or (block_bytes, transactions) != (
                    meta["blockBytes"],
                    meta["transactions"],
                ):
                    raise ValueError("wrong epoch totals")
        if next(reader, None) is not None or raw is not None and offset != len(raw):
            raise ValueError("extra measurements")
    return bytes(clocks), sequence.hexdigest()


def run_replay(folder, binaries, work, deadline):
    epochs = audit(work, FIRST, END)
    if (
        epochs[0]["ancestor"] != INITIAL
        or epochs[-1]["tip"] != FINAL
        or sum(e["blocks"] for e in epochs) != BLOCKS
    ):
        raise ValueError("wrong mainnet endpoints")
    state = work / "full/db/ledger" / str(START) / "state"
    initial = snapshot(state, FIRST - 1)[FIRST]
    raw = folder / "raw"
    raw.mkdir()
    expected = {label: digest(binary) for label, binary in binaries.items()}
    for name, arm in order():
        warmup = name.startswith("warmup")
        prefix = raw / name
        label = "stock" if arm == "U" else "candidate"
        if digest(binaries[label]) != expected[label]:
            raise ValueError("binary changed during replay")
        before = boundary()
        verify([before], replay=True)
        print("Starting", name, flush=True)
        replay(
            binaries[label],
            work,
            prefix,
            arm == "E",
            128 if warmup else BLOCKS,
            encoder=arm == "E" and name != "warmup-original",
            upstream=arm == "U",
            timeout=int(deadline - time.time()),
        )
        after = boundary()
        record = dict(name=name, arm=arm, before=before, after=after)
        encode(folder / (name + ".cbor.gz"), record)
        verify([before, after])
        if warmup:
            if name == "warmup-root":
                verify_smoke(raw, 128)
            continue
        record["log"] = retained_log(prefix.with_suffix(".log"))
        collect_pass(record, prefix, work, epochs, arm, initial)
        encode(folder / (name + ".cbor.gz"), record)
        print(name, "verified", record["metrics"]["replayNs"], flush=True)


def check_clocks(clocks, arm, epochs):
    values = array("Q")
    if len(clocks) != BLOCKS * CLOCK.size:
        raise ValueError("incomplete block clocks")
    for row in epochs:
        start = len(values)
        length = int(row["blocks"])
        hooks = array("Q")
        for us, ns in CLOCK.iter_unpack(
            memoryview(clocks)[start * CLOCK.size : (start + length) * CLOCK.size]
        ):
            if arm == "U" and ns:
                raise ValueError("upstream hook time")
            values.append(us * 1000 + ns)
            hooks.append(ns)
        if arm != "U" and (
            row["validationP99Ns"] != percentile(values[start:], 0.99)
            or row["hookNs"] != sum(hooks)
            or row["hookP99Ns"] != percentile(hooks, 0.99)
            or row["firstHookNs"] != hooks[0]
            or row["validationNs"] != sum(values[start:])
        ):
            raise ValueError("inconsistent clocks")
    if len(values) != BLOCKS:
        raise ValueError("wrong total length")
    return percentile(values, 0.99)


def hook_diagnostics(clocks):
    """Describe the timed hook alone, excluding the ledger clock and file writes."""
    hooks = array("Q", (ns for _, ns in CLOCK.iter_unpack(clocks)))
    if len(hooks) != BLOCKS:
        raise ValueError("incomplete hook timings")
    return sum(hooks), percentile(hooks, 0.99), max(hooks)


def collect_pass(record, prefix, work, epochs, arm, initial):
    log = prefix.with_suffix(".log")
    record["metrics"] = process(log, common_clock=True)
    if arm != "U":
        pools = prefix.with_suffix(".pools")
        if initial != inputs(pools, FIRST, epochs[0]["activeStake"]):
            raise ValueError("checkpoint stake mismatch")
        record["pools"] = digest(pools)
        _, record["epochs"] = checks(work, prefix, arm == "E", epochs)
    record["clocks"], record["slots"] = export_clocks(prefix, arm, work, epochs)


def check_pass(row, arm, ref, distributions):
    with TemporaryDirectory() as d:
        path = Path(d) / "run.log"
        path.write_text(row["log"])
        metrics = process(path, common_clock=True)
    if (
        metrics != row["metrics"]
        or not 0 < metrics["replayNs"] <= row["after"]["ns"] - row["before"]["ns"]
    ):
        raise ValueError("changed process counters")
    if row["slots"] != ORDER_DIGEST:
        raise ValueError("mismatched input order")
    epochs = ref
    if arm != "U":
        distributions.add(row["pools"])
        epochs = row["epochs"]
        fields = (
            "epoch",
            "firstSlot",
            "lastSlot",
            "blocks",
            "transactions",
            "blockBytes",
            "activeStake",
            "tip",
            "pools",
            "zeroStakePools",
            "stakeRoot",
        )
        if arm == "E":
            fields += ("sequenceSha256",)
        for actual, expected in zip(epochs, ref, strict=True):
            if any(str(actual[k]) != expected[k] for k in fields):
                raise ValueError("changed mainnet commitments")
    metrics["p99ValidationNs"] = check_clocks(row["clocks"], arm, epochs)
    return metrics


def replay_report(folder, windows):
    ref = reference()
    rounds = [{} for _ in ROUNDS]
    distributions = set()
    for name, arm in order():
        row = read_cbor(folder, name)
        if (row["name"], row["arm"]) != (name, arm):
            raise ValueError("wrong run order")
        windows.append((row["before"], row["after"]))
        if name.startswith("warmup"):
            continue
        metrics = check_pass(row, arm, ref, distributions)
        rounds[int(name.split("-")[0])][arm] = metrics
    if len(distributions) != 1:
        raise ValueError("mismatched inputs")
    comparisons = {}
    for key in PAIRS:
        a, b = key
        deltas = [compare(r[a], r[b]) for r in rounds]
        comparisons[key] = dict(
            deltas=deltas, bounds=effects([dict(delta=d) for d in deltas])
        )
    return dict(rounds=rounds, comparisons=comparisons)
