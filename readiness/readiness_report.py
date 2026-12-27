"""Compare full validation replays with independently decoded transaction and stake trees."""

import argparse
from array import array
import csv
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import re
from statistics import median
import struct

from bech32 import bech32_decode, convertbits

from archive import FIRST, END, RECORD, audit
from pair_input import MAGIC, combine
from replay_mainnet import FINAL, INITIAL, START
from vectors import rows, u64
from stake import snapshot

SAMPLE = struct.Struct(">QQQ32s32s32s")
POOL = struct.Struct(">28sQ")
ZERO = bytes(32)


def percentile(values, fraction):
    if not values:
        raise ValueError("empty sample")
    return sorted(values)[ceil(len(values) * fraction) - 1]


def change(on, off):
    if off <= 0 or on <= 0:
        raise ValueError("missing or invalid process measurement")
    return 100 * (on - off) / off


def process(path, final=FINAL, *, common_clock=False):
    log = path.read_text()

    def value(expression):
        values = re.findall(expression, log, re.MULTILINE)
        if len(values) != 1:
            raise ValueError(f"ambiguous or missing {expression!r} in {path}")
        return int(values[0].replace(",", ""))

    if " LedgerApply" not in log or "s] Done" not in log or final not in log:
        raise ValueError(f"incomplete full validation in {path}")
    if common_clock:
        # Both the original db-analyser and the adapter bracket the ledger
        # benchmark with these same monotonic timestamps.
        from decimal import Decimal
        def timestamp(label):
            (seconds,) = re.findall(r"^\[([0-9.]+)s\] " + label, log, re.M)
            return int(Decimal(seconds) * 10**9)
        duration = timestamp("Done") - timestamp("Started BenchmarkLedgerOps")
        if duration <= 0:
            raise ValueError("invalid analyser clock")
    else:
        duration = value(r"^replay_ns=(\d+)$")
    result = dict(
        replayNs=duration,
        processSeconds=float(re.search(r"^process_seconds=([.\d]+)$", log, re.M)[1]),
        allocatedBytes=value(r"([\d,]+) bytes allocated in the heap"),
        maximumResidency=value(r"([\d,]+) bytes maximum residency"),
    )
    if "maximum resident set size" in log:
        result.update(
            peakRss=value(r"(\d+) +maximum resident set size"),
            faults=value(r"(\d+) +page faults"),
            instructions=value(r"(\d+) +instructions retired"),
            peakFootprint=value(r"(\d+) +peak memory footprint"),
        )
    else:
        result["peakRss"] = 1024 * value(r"Maximum resident set size \(kbytes\):\s+(\d+)")
    return result


def read_pools(stream, epoch, total):
    e, amount, count = RECORD.unpack(stream.read(RECORD.size))
    if (e, amount) != (epoch, total) or not 0 < count <= 1_000_000:
        raise ValueError(f"invalid distribution for epoch {epoch}")
    raw = stream.read(POOL.size * count)
    pairs = list(POOL.iter_unpack(raw))
    if (
        len(pairs) != count
        or sum(v for _, v in pairs) != total
        or [k for k, _ in pairs] != sorted({k for k, _ in pairs})
    ):
        raise ValueError(f"invalid pool rows in epoch {epoch}")
    return dict(pairs), rows(4, [k + u64(v) for k, v in pairs], amount)


def positive_weights(path, epoch):
    entry = json.loads(path.read_text())
    if entry["epoch"] + 2 != epoch:
        raise ValueError("unexpected stake archive epoch")
    result = {}
    for name, amount in entry["stake_distribution"].items():
        hrp, words = bech32_decode(name)
        if hrp != "pool" or not words:
            raise ValueError("invalid stake pool address")
        raw = bytes(convertbits(words, 5, 8, False))
        if len(raw) != 28 or raw in result or not isinstance(amount, int) or amount <= 0:
            raise ValueError("invalid stake row")
        result[raw] = amount
    return result


def inputs(path, epoch, total):
    with path.open("rb") as f:
        while head := f.read(RECORD.size):
            e, amount, count = RECORD.unpack(head)
            if e == epoch:
                f.seek(-RECORD.size, 1)
                return read_pools(f, epoch, total)[0]
            f.seek(POOL.size * count, 1)
    raise ValueError(f"missing active distribution for epoch {epoch}")


def verify_sample(raw, slot, epoch, tx, stake, enabled):
    s, e, elapsed, tx_hash, stake_hash, root = SAMPLE.unpack(raw)
    if (s, e) != (slot, epoch):
        raise ValueError(f"wrong replay position at {slot}")
    expected = (
        (tx, stake, combine(MAGIC, slot, epoch, tx, stake)) if enabled else (ZERO, ZERO, ZERO)
    )
    if (tx_hash, stake_hash, root) != expected:
        raise ValueError(f"incorrect commitment at {slot}")
    return elapsed, root


def checks(work, prefix, enabled, epochs):
    mode = prefix.name
    data = process(prefix.with_suffix(".log"), epochs[-1]["tip"])
    summaries = []
    times = array("Q")
    hooks = array("Q")
    with (
        prefix.with_suffix(".csv").open() as ledger,
        prefix.with_suffix(".samples").open("rb") as timings,
        prefix.with_suffix(".pools").open("rb") as pools,
    ):
        it = csv.reader(ledger, delimiter="\t")
        fields = [s.strip() for s in next(it)]
        slot_idx, us_idx, byte_idx = (
            fields.index(col) for col in ("slot", "totalTime", "blockBytes")
        )
        for meta in epochs:
            epoch = meta["epoch"]
            weights, stake = read_pools(pools, epoch, meta["activeStake"])
            positive = positive_weights(work / "stake" / f"{epoch - 2}.json", epoch)
            if {k: v for k, v in weights.items() if v} != positive:
                raise ValueError(f"stake distribution mismatch at {epoch}")
            trace = work / "trace" / str(epoch)
            block_bytes = tx_count = 0
            begin = len(times)
            sequence = sha256()
            with (
                (trace / "blocks.bin").open("rb") as events,
                (trace / "roots.bin").open("rb") as roots,
            ):
                for _ in range(meta["blocks"]):
                    slot, e, count = RECORD.unpack(events.read(RECORD.size))
                    if e != epoch or len(events.read(32 * count)) != 32 * count:
                        raise ValueError("invalid block trace")
                    tx = roots.read(32)
                    row = next(it)
                    if (
                        len(tx) != 32
                        or int(row[slot_idx]) != slot
                        or int(row[byte_idx + 1]) != count
                    ):
                        raise ValueError(f"ledger mismatch at {slot}")
                    elapsed, root = verify_sample(
                        timings.read(SAMPLE.size), slot, e, tx, stake, enabled
                    )
                    sequence.update(u64(slot) + root)
                    hooks.append(elapsed)
                    times.append(1000 * int(row[us_idx]) + elapsed)
                    block_bytes += int(row[byte_idx])
                    tx_count += count
                if events.read(1) or roots.read(1):
                    raise ValueError(f"trailing trace data at {epoch}")
            if (block_bytes, tx_count) != (meta["blockBytes"], meta["transactions"]):
                raise ValueError(f"unexpected ledger totals at {epoch}")
            result = {
                k: meta[k]
                for k in (
                    "epoch",
                    "firstSlot",
                    "lastSlot",
                    "blocks",
                    "transactions",
                    "blockBytes",
                    "activeStake",
                    "tip",
                )
            }
            result.update(
                pools=len(weights),
                zeroStakePools=len(weights) - len(positive),
                stakeRoot=stake.hex(),
                validationP99Ns=percentile(times[begin:], 0.99),
                firstHookNs=hooks[begin],
                hookP99Ns=percentile(hooks[begin:], 0.99),
                hookNs=sum(hooks[begin:]),
                validationNs=sum(times[begin:]),
            )
            if enabled:
                result["sequenceSha256"] = sequence.hexdigest()
            summaries.append(result)
        if next(it, None) is not None or timings.read(1) or pools.read(1):
            raise ValueError(f"trailing data in {mode}")
    data.update(
        p99ValidationNs=percentile(times, 0.99),
        p99HookNs=percentile(hooks, 0.99),
        maxHookNs=max(hooks),
        hookNs=sum(hooks),
        medianHookNs=median(hooks),
    )
    return data, summaries


def compare(on, off):
    return dict(
        replayPercent=change(on["replayNs"], off["replayNs"]),
        processPercent=change(on["processSeconds"], off["processSeconds"]),
        validationP99DeltaMs=(on["p99ValidationNs"] - off["p99ValidationNs"]) / 1e6,
        **{
            key + "Percent": change(on[key], off[key])
            for key in (
                "peakRss",
                "peakFootprint",
                "maximumResidency",
                "allocatedBytes",
                "instructions",
            )
            if key in on and key in off
        },
    )


def report(work, measurements, output, rounds):
    epochs = audit(work, FIRST, END)
    if epochs[0]["ancestor"] != INITIAL or epochs[-1]["tip"] != FINAL:
        raise ValueError("unexpected endpoint")
    initial_mark = snapshot(work / "full/db/ledger" / str(START) / "state", FIRST - 1)[FIRST]
    runs = []
    reference = None
    pool_digest = None
    output.mkdir(exist_ok=True, parents=True)
    for i in range(rounds):
        result = {}
        for mode in ("on", "off"):
            prefix = measurements / f"{i}-{mode}"
            print("Checking", prefix.name, flush=True)
            digest = sha256(prefix.with_suffix(".pools").read_bytes()).digest()
            if pool_digest is not None and digest != pool_digest:
                raise ValueError("different stake inputs across runs")
            if pool_digest is None and initial_mark != inputs(
                prefix.with_suffix(".pools"), FIRST, epochs[0]["activeStake"]
            ):
                raise ValueError(
                    "initial distribution differs from independent checkpoint decode"
                )
            pool_digest = digest
            result[mode], metrics = checks(work, prefix, mode == "on", epochs)
            if mode == "on":
                current = [row["sequenceSha256"] for row in metrics]
                if reference and current != reference:
                    raise ValueError("enabled runs disagree")
                reference = current
            with (output / f"{i}-{mode}.csv").open("w") as out:
                writer = csv.DictWriter(out, fieldnames=metrics[0], lineterminator="\n")
                writer.writeheader()
                writer.writerows(metrics)
        result["delta"] = compare(result["on"], result["off"])
        runs.append(result)
    summary = dict(
        firstEpoch=FIRST,
        lastEpoch=END - 1,
        blocks=sum(e["blocks"] for e in epochs),
        transactions=sum(e["transactions"] for e in epochs),
        blockBytes=sum(e["blockBytes"] for e in epochs),
        runs=runs,
    )
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("work", "measurements", "output"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--rounds", type=int, default=1)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("expected positive number of paired replays")
    report(args.work, args.measurements, args.output, args.rounds)
