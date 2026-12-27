"""Check both commitment libraries on 30 epochs of decoded mainnet inputs."""

import argparse
import csv
import gzip
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory

from allocation import BUILDS, DATA, digest, encode, read_cbor
from archive import RECORD, audit
from readiness_report import read_pools
from vectors import u64

# Per block retain the ID count and the two pairs of thread counter deltas.
SAMPLE = struct.Struct(">IIIII")
RESULT = struct.Struct(">Q32sQ32s")
POOL = struct.Struct(">Q32s")


def reference():
    with (DATA / "0-on.csv").open() as f:
        rows = list(csv.DictReader(f))
    if [int(s["epoch"]) for s in rows] != list(range(640, 670)):
        raise ValueError("wrong mainnet window")
    return rows


def run(output, work, binaries):
    audited = audit(work, 640, 670)
    pool_data = BytesIO(
        gzip.decompress((DATA / "encoding-linux/pools.bin.gz").read_bytes())
    )
    records = []
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "weights"
        for i, (expected, meta) in enumerate(zip(reference(), audited, strict=True)):
            epoch = int(expected["epoch"])
            if meta["tip"] != expected["tip"]:
                raise ValueError("trace tip changed")
            begin = pool_data.tell()
            _, stake = read_pools(pool_data, epoch, int(expected["activeStake"]))
            path.write_bytes(pool_data.getvalue()[begin : pool_data.tell()])
            trace = work / "trace" / str(epoch)
            blocks = trace / "blocks.bin"
            order = BUILDS if i % 2 == 0 else BUILDS[::-1]
            data = {
                k: subprocess.check_output([binaries[k], path, blocks]) for k in order
            }
            counts = {k: POOL.unpack_from(buf) for k, buf in data.items()}
            if any(root != stake for _, root in counts.values()):
                raise ValueError("stake root changed")
            samples = bytearray()
            sequence = sha256()
            with blocks.open("rb") as f, (trace / "roots.bin").open("rb") as roots:
                for j in range(int(expected["blocks"])):
                    slot, e, n = RECORD.unpack(f.read(RECORD.size))
                    if e != epoch or len(f.read(32 * n)) != 32 * n:
                        raise ValueError("incorrect input trace")
                    offset = POOL.size + j * RESULT.size
                    a, b = [RESULT.unpack_from(data[k], offset) for k in BUILDS]
                    if a[1] != roots.read(32) or a[1] != b[1] or a[3] != b[3]:
                        raise ValueError(f"commitment mismatch at slot {slot}")
                    sequence.update(u64(slot) + a[3])
                    samples.extend(SAMPLE.pack(n, a[0], a[2], b[0], b[2]))
                if (
                    f.read(1)
                    or roots.read(1)
                    or any(len(buf) != offset + RESULT.size for buf in data.values())
                ):
                    raise ValueError("unexpected trailing input or output")
            if (
                sequence.hexdigest() != expected["sequenceSha256"]
                or stake.hex() != expected["stakeRoot"]
            ):
                raise ValueError("different published commitment sequence")
            records.append(
                dict(
                    epoch=epoch,
                    stakeRoot=stake.hex(),
                    stakeBytes=[counts[k][0] for k in BUILDS],
                    sequenceSha256=sequence.hexdigest(),
                    inputSha256=digest(blocks),
                    samples=bytes(samples),
                )
            )
            print(epoch, "checked", expected["blocks"], flush=True)
    if pool_data.read(1):
        raise ValueError("unexpected trailing pools")
    encode(
        output / "mainnet.cbor.gz",
        dict(builds={k: digest(v) for k, v in binaries.items()}, epochs=records),
    )


def bucket(n):
    if n == 0:
        return "empty"
    if n == 1:
        return "one"
    if n < 10:
        return "2-9"
    if n < 100:
        return "10-99"
    return "100+"


def check_traces(first, second):
    a, b = [read_cbor(d, "mainnet") for d in (first, second)]
    if (
        a["builds"]["primed"] != b["builds"]["primed"]
        or a["builds"]["lean"] == b["builds"]["lean"]
    ):
        raise ValueError("different control or repeated candidate")
    for x, y in zip(a["epochs"], b["epochs"], strict=True):
        if x["inputSha256"] != y["inputSha256"] or any(
            u[0] != v[0]
            for u, v in zip(
                SAMPLE.iter_unpack(x["samples"]),
                SAMPLE.iter_unpack(y["samples"]),
                strict=True,
            )
        ):
            raise ValueError("different mainnet input")


def reduction(old, new):
    if min(old, new) <= 0:
        raise ValueError("empty allocation")
    return dict(primed=old, lean=new, savedPct=100 * (old - new) / old)


def report(folder):
    data = read_cbor(folder, "mainnet")
    if set(data["builds"]) != set(BUILDS) or len(set(data["builds"].values())) != 2:
        raise ValueError("wrong library binaries")
    totals = [0] * 6
    blocks = txs = regressions = 0
    groups = {k: [0, 0, 0] for k in ("empty", "one", "2-9", "10-99", "100+")}
    changes = []
    for row, expected in zip(data["epochs"], reference(), strict=True):
        if (
            row["epoch"] != int(expected["epoch"])
            or row["sequenceSha256"] != expected["sequenceSha256"]
            or row["stakeRoot"] != expected["stakeRoot"]
            or len(row["samples"]) != SAMPLE.size * int(expected["blocks"])
            or len(bytes.fromhex(row["inputSha256"])) != 32
            or min(row["stakeBytes"]) <= 0
        ):
            raise ValueError("invalid epoch record")
        old_pool, new_pool = row["stakeBytes"]
        acc = [old_pool, new_pool, 0, 0, 0, 0]
        transactions = 0
        for n, a, b, c, d in SAMPLE.iter_unpack(row["samples"]):
            if b == 0 or d == 0 or n and min(a, c) == 0:
                raise ValueError("incomplete block counters")
            blocks += 1
            transactions += n
            regressions += c > a
            acc[2] += a
            acc[3] += c
            acc[4] += b
            acc[5] += d
            key = bucket(n)
            group = groups[key]
            group[0] += 1
            group[1] += a
            group[2] += c
        if transactions != int(expected["transactions"]):
            raise ValueError("unexpected transaction count")
        txs += transactions
        totals = [x + y for x, y in zip(totals, acc, strict=True)]
        changes.append(reduction(sum(acc[::2]), sum(acc[1::2]))["savedPct"])
    return dict(
        epochs=len(changes),
        blocks=blocks,
        transactions=txs,
        stakeBytes=reduction(*totals[:2]),
        txBytes=reduction(*totals[2:4]),
        combineBytes=reduction(*totals[4:]),
        totalBytes=reduction(sum(totals[::2]), sum(totals[1::2])),
        savingsPctByEpoch=changes,
        blocksWithHigherTxAllocation=regressions,
        txBytesByCount={
            k: dict(blocks=n, primed=a, lean=b) for k, (n, a, b) in groups.items()
        },
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument(
        "--run", type=Path, nargs=3, metavar=("TRACE_WORK", "PRIMED", "LEAN")
    )
    args = cli.parse_args()
    if args.run:
        run(
            args.folder,
            args.run[0],
            dict(zip(BUILDS, (p.resolve() for p in args.run[1:]), strict=True)),
        )
    print(report(args.folder))
