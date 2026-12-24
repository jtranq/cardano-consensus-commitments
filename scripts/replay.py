#!/usr/bin/env python3
"""Run the pinned mainnet replay in a disposable fixture directory."""

import argparse
import os
from pathlib import Path
import platform
import subprocess
import time

START = "206226640"
MODES = ["baseline", "transactions", "utxo", "stake", "combined", "audit", "trace",
         "persistent", "control", "resume", "incremental", "restart",
         "pair-off", "pair-tx", "pair-stake", "pair-both", "pair-check"]


def command(binary, work, out, mode):
    env = {k: v for k, v in os.environ.items() if not k.startswith("CARDANO_COMMITMENT_")}
    timer = ["/usr/bin/time", "-l" if platform.system() == "Darwin" else "-v"]
    pair = mode.startswith("pair-") and mode != "pair-check"
    config = "config-11.1" if pair else "config"
    args = timer + [str(binary), "--config", f"{config}/mainnet-config.json", "--db", "db", "--in-mem"]
    start_slot, count = START, "1024"
    if pair:
        start_slot, count = "205199980", "51770"
    if mode in ("trace", "persistent", "control", "incremental", "pair-check"):
        start_slot, count = "205977556", "13535"
    policy = "incremental" if mode in ("incremental", "restart") else "persistent"
    if mode in ("resume", "restart"):
        # Replay the last checkpoint interval against the previous published root.
        log = (out / f"{policy}.log").read_text().splitlines()
        checkpoints = [line.split(",") for line in log if line.startswith("checkpoint,")]
        if len(checkpoints) < 2 or checkpoints[-1][1] != "206246905":
            raise ValueError(f"Run {policy} before {mode}")
        start_slot, count = checkpoints[-2][1], checkpoints[-1][4]
        env["CARDANO_COMMITMENT_RESUME"] = checkpoints[-2][3]
    args.extend(["--analyse-from", start_slot, "--num-blocks-to-process", count,
                 "--benchmark-ledger-ops", "--out-file", str(out / f"{mode}.csv")])
    if mode == "trace":
        env["CARDANO_COMMITMENT_BENCH"] = "trace"
        env["CARDANO_COMMITMENT_TRACE"] = str(out / "deltas.bin")
    elif mode in ("persistent", "resume", "incremental", "restart"):
        env["CARDANO_COMMITMENT_BENCH"] = policy
        env["CARDANO_COMMITMENT_STORE"] = str(out / ("store" if policy == "persistent" else "incremental-store"))
        env["CARDANO_COMMITMENT_CSV"] = str(out / f"{mode}.roots.csv")
    elif mode not in ("baseline", "control", "pair-off"):
        env["CARDANO_COMMITMENT_BENCH"] = {"audit": "combined", "pair-check": "pair-both"}.get(mode, mode)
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
    for mode in args.modes:
        snapshot = "205199980" if mode.startswith("pair-") and mode != "pair-check" else "205977556"
        if not (work / "db/ledger" / snapshot / "meta").is_file():
            raise SystemExit(f"Expected the disposable fixture for slot {snapshot}")
    for policy, name in (("persistent", "store"), ("incremental", "incremental-store")):
        if policy in args.modes and (out / name).exists():
            raise SystemExit("Use a fresh output directory for a new store")
    for mode in args.modes:
        command(args.binary.resolve(), work, out, mode)
