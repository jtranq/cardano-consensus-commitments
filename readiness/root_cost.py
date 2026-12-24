"""Compare constructing a proof trie to computing its root on identical decoded blocks."""

import argparse
import csv
from hashlib import sha256
from io import StringIO
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile

from archive import FIRST, END, RECORD, audit
from readiness_report import inputs, MAGIC, percentile, POOL
from vectors import u64


def fixture(work, pools, row, output):
    epoch = row["epoch"]
    pairs = inputs(pools, epoch, row["activeStake"])
    with output.open("wb") as f:
        f.write(struct.pack(">4sII", b"CCP1", MAGIC, 1))
        f.write(RECORD.pack(epoch, row["activeStake"], len(pairs)))
        for key, value in pairs.items():
            f.write(POOL.pack(key, value))
        with (work / "trace" / str(epoch) / "blocks.bin").open("rb") as blocks:
            shutil.copyfileobj(blocks, f)


def run(binary, path, mode, row, iteration, reference):
    proc = subprocess.run(
        [binary, path, mode, "+RTS", "-T", "-A16m", "-RTS"],
        text=True,
        capture_output=True,
        check=True,
    )
    sequence = sha256()
    times = []
    for record in csv.DictReader(StringIO(proc.stdout)):
        sequence.update(u64(int(record["slot"])) + bytes.fromhex(record["root"]))
        times.append(int(record["ns"]))
    if len(times) != row["blocks"] or sequence.hexdigest() != reference:
        raise ValueError(f"root sequence differs for {mode} in {row['epoch']}")
    stats = {k: int(v) for k, v in re.findall(r"^(\w+)=(\d+)$", proc.stderr, re.M)}
    return dict(
        epoch=row["epoch"],
        iteration=iteration,
        mode=mode,
        blocks=len(times),
        transactions=row["transactions"],
        loopNs=stats["loop_ns"],
        allocatedBytes=stats["loop_allocated"],
        p99Ns=percentile(times, 0.99),
        maxNs=max(times),
    )


def measure(binary, work, pools, output, rounds):
    with (output / "0-on.csv").open() as f:
        expected = {int(r["epoch"]): r["sequenceSha256"] for r in csv.DictReader(f)}
    samples = []
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        path = Path(tmp) / "events.bin"
        for meta in audit(work, FIRST, END):
            e = meta["epoch"]
            fixture(work, pools, meta, path)
            for i in range(rounds):
                modes = ["Both", "RootOnly"]
                if (i + e) % 2:
                    modes.reverse()
                for mode in modes:
                    samples.append(run(binary, path, mode, meta, i, expected[e]))
            print("checked", e, flush=True)
    with (output / "root-cost.csv").open("w") as f:
        writer = csv.DictWriter(f, fieldnames=samples[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(samples)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ("binary", "work", "pools", "output"):
        cli.add_argument(key, type=Path)
    cli.add_argument("--rounds", type=int, default=4)
    args = cli.parse_args()
    if args.rounds < 1:
        cli.error("positive round count required")
    measure(args.binary.resolve(), args.work, args.pools, args.output, args.rounds)
