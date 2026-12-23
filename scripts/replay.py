#!/usr/bin/env python3
"""Run the pinned mainnet replay in a disposable fixture directory."""

import argparse
import os
from pathlib import Path
import platform
import subprocess
import time

START = "206226640"
MODES = ["baseline", "transactions", "utxo", "stake", "combined", "audit", "trace"]


def command(binary, work, out, mode):
    env = {k: v for k, v in os.environ.items() if not k.startswith("CARDANO_COMMITMENT_")}
    timer = ["/usr/bin/time", "-l" if platform.system() == "Darwin" else "-v"]
    args = timer + [str(binary), "--config", "config/mainnet-config.json", "--db", "db", "--in-mem"]
    start_slot, count = ("205977556", "13535") if mode == "trace" else (START, "1024")
    args.extend(["--analyse-from", start_slot, "--num-blocks-to-process", count,
                 "--benchmark-ledger-ops", "--out-file", str(out / f"{mode}.csv")])
    if mode == "trace":
        env["CARDANO_COMMITMENT_BENCH"] = "trace"
        env["CARDANO_COMMITMENT_TRACE"] = str(out / "deltas.bin")
    elif mode != "baseline":
        env["CARDANO_COMMITMENT_BENCH"] = "combined" if mode == "audit" else mode
        env["CARDANO_COMMITMENT_CSV"] = str(out / f"{mode}.roots.csv")
    if mode == "audit":
        env["CARDANO_COMMITMENT_AUDIT"] = str(out)
    args.extend(["+RTS", "-N1", "-T", "-s", "-A64m", "-F2", "-xn", "-RTS"])
    print(f"Starting {mode}", flush=True)
    log = out / f"{mode}.log"
    with log.open("w") as f:
        start = time.monotonic()
        result = subprocess.run(args, cwd=work, env=env, stdout=f, stderr=subprocess.STDOUT)
        elapsed = time.monotonic() - start
        print(f"process_seconds={elapsed:.3f}", file=f)
    if result.returncode:
        raise SystemExit(f"{mode} failed. See {log}")
    print(f"Finished {mode} in {elapsed:.2f} s", flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("binary", type=Path)
    cli.add_argument("work", type=Path)
    cli.add_argument("--output", type=Path)
    cli.add_argument("--modes", nargs="+", choices=MODES, default=["audit"])
    args = cli.parse_args()
    work = args.work.resolve()
    out = (args.output or work / "runs").resolve()
    out.mkdir(exist_ok=True, parents=True)
    if not (work / "db/ledger/205977556/meta").is_file():
        raise SystemExit("Expected the disposable mainnet fixture")
    for mode in args.modes:
        command(args.binary.resolve(), work, out, mode)
