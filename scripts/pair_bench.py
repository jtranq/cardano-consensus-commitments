#!/usr/bin/env python3
"""Repeat commitment-only replays in fresh processes over the same normalized trace."""

import argparse
from pathlib import Path
import platform
import subprocess

MODES = ["Off", "Tx", "Stake", "Both"]
REPEATS = 8


def run(binary, directory):
    timer = ["/usr/bin/time", "-l" if platform.system() == "Darwin" else "-v"]

    def sample(mode, suffix=""):
        name = mode + suffix
        print(name, flush=True)
        cmd = timer + [str(binary), "events.bin", mode, "+RTS", "-T", "-s", "-A16m", "-RTS"]
        with (directory / (name + ".csv")).open("w") as out, (directory / (name + ".log")).open("w") as log:
            subprocess.run(cmd, cwd=directory, stdout=out, stderr=log, check=True)

    for i in range(REPEATS):
        offset = i % len(MODES)
        for mode in MODES[offset:] + MODES[:offset]:
            sample(mode, str(i))
    sample("Live")
    sample("Rollback")
    sample("Proofs")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("binary", type=Path)
    cli.add_argument("directory", type=Path)
    args = cli.parse_args()
    run(args.binary.resolve(), args.directory)
