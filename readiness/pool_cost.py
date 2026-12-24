"""Compare proof-tree and rolling stake roots on all archived mainnet distributions."""

import argparse
import csv
from io import StringIO
from pathlib import Path
import struct
import subprocess
import tempfile

from archive import FIRST, END, RECORD
from readiness_report import MAGIC, read_pools


def fixture(pools, reference, path):
    with reference.open() as f:
        rows = list(csv.DictReader(f))
    if [int(r["epoch"]) for r in rows] != list(range(FIRST, END)):
        raise ValueError("unexpected epoch window")
    expected = {}
    with pools.open("rb") as f:
        for r in rows:
            entries, digest = read_pools(f, int(r["epoch"]), int(r["activeStake"]))
            if digest.hex() != r["stakeRoot"] or len(entries) != int(r["pools"]):
                raise ValueError("independent stake root mismatch")
            expected[r["epoch"]] = digest.hex()
        if f.read():
            raise ValueError("extra epochs in input")
    # CCP1 requires a nonempty block trace. No transactions are used by either mode.
    path.write_bytes(
        struct.pack(">4sII", b"CCP1", MAGIC, len(rows))
        + pools.read_bytes()
        + RECORD.pack(int(rows[0]["firstSlot"]), FIRST, 0)
    )
    return expected


def measure(binary, pools, reference, output, rounds):
    if rounds < 1:
        raise ValueError("expected positive rounds")
    data = []
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "stake.bin"
        expected = fixture(pools, reference, path)
        modes = ["PoolTree", "PoolRoot"]
        for i in range(rounds):
            for mode in modes:
                p = subprocess.run(
                    [binary, path, mode, "+RTS", "-T", "-A16m", "-RTS"],
                    text=True,
                    capture_output=True,
                    check=True,
                )
                samples = list(csv.DictReader(StringIO(p.stdout)))
                if [s["epoch"] for s in samples] != list(expected):
                    raise ValueError("missing or repeated stake sample")
                for sample in samples:
                    if sample["root"] != expected[sample["epoch"]]:
                        raise ValueError("incorrect Haskell stake root")
                    if min(int(sample[k]) for k in ("ns", "allocatedBytes")) <= 0:
                        raise ValueError("invalid timing or allocation measurement")
                    data.append(dict(trial=i, mode=mode, **sample))
            modes.reverse()
    with output.open("w") as f:
        writer = csv.DictWriter(f, fieldnames=data[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(data)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ("binary", "pools", "reference", "output"):
        cli.add_argument(key, type=Path)
    cli.add_argument("--rounds", type=int, default=10)
    measure(**vars(cli.parse_args()))
