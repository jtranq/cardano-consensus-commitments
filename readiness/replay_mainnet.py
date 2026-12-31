"""Replay a complete sequence of Conway epochs in matched fresh processes."""

import argparse
import os
from pathlib import Path
import platform
import shutil
import subprocess
import time

from archive import FIRST, END, audit

START = 191116786
INITIAL = "dc0ddf012ab72b81a89f2a4c2f8047e4bb829b2e49ad61e00eca10ff446c4f55"
FINAL = "005bc32f66e2b81fd7f3e2998ff69de24effcfac9a456165064a0404766a0f4e"


def replay(
    binary,
    work,
    prefix,
    enabled,
    count,
    *,
    root_only=False,
    encoder=False,
    timeout=None,
    start_slot=START,
    trace=False,
    upstream=False,
    memory_factor=None,
    aggregate=False,
):
    snapshot = work / "full/db/ledger" / str(start_slot)
    for filename in ("state", "tables", "meta"):
        if not (snapshot / filename).is_file():
            raise FileNotFoundError(snapshot / filename)
    env = {k: v for k, v in os.environ.items() if not k.startswith("CARDANO_COMMITMENT_")}
    env["LC_ALL"] = "C"
    mode = "readiness-off"
    if enabled:
        mode = "readiness-root" if root_only else "readiness-on"
        if encoder:
            mode = "readiness-encoder"
    if aggregate:
        if upstream or trace or root_only or (enabled and not encoder):
            raise ValueError("aggregate replay requires the encoder or its disabled control")
        mode = "aggregate-encoder" if enabled else "aggregate-off"
    if upstream:
        if enabled or trace:
            raise ValueError("upstream has no commitment instrumentation")
        mode = "upstream"
    else:
        env.update(CARDANO_COMMITMENT_BENCH=mode, CARDANO_COMMITMENT_OUTPUT=str(prefix))
    args = [
        "/usr/bin/time",
        "-l" if platform.system() == "Darwin" else "-v",
        str(binary),
        "--config",
        "config-11.1/mainnet-config.json",
        "--db",
        "db",
        "--in-mem",
        "--analyse-from",
        str(start_slot),
        "--num-blocks-to-process",
        str(count),
        "--benchmark-ledger-ops",
        "--out-file",
        str(prefix.with_suffix(".csv")),
        "+RTS",
        "-N1",
        "-T",
        "-s",
        "-A64m",
        "-F2",
        "-xn",
        "-RTS",
    ]
    if memory_factor is not None:
        if trace or memory_factor not in ("2", "1.5"):
            raise ValueError("unexpected memory diagnostic")
        args[args.index("-F2")] = "-F" + memory_factor
        args[-1:-1] = ["-l-ag", "-ol" + str(prefix.with_suffix(".eventlog"))]
    if trace:
        args[-1:-1] = ["-l-agun", "-ol" + str(prefix.with_suffix(".eventlog"))]
    if timeout is not None:
        if timeout <= 0:
            raise TimeoutError("replay time budget exhausted")
        args = ["timeout", "--kill-after=30s", str(timeout), *args]
    print(f"Starting {prefix.name} over {count} blocks", flush=True)
    with prefix.with_suffix(".log").open("x") as log:
        print(f"commitment_mode={mode}", file=log, flush=True)
        start = time.monotonic()
        result = subprocess.run(
            args, cwd=work / "full", stdout=log, stderr=subprocess.STDOUT, env=env
        )
        elapsed = time.monotonic() - start
        print(f"process_seconds={elapsed:.6f}", file=log)
    if aggregate and any(prefix.with_suffix(s).exists() for s in (".samples", ".pools", ".csv")):
        raise ValueError("unexpected per-block export")
    if result.returncode or (
        not upstream and not aggregate and prefix.with_suffix(".samples").stat().st_size != 120 * count
    ):
        raise RuntimeError(f"incomplete ledger replay, inspect {prefix.name}.log")
    print(f"Finished {prefix.name} in {elapsed:.2f} s", flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("binary", type=Path)
    cli.add_argument("work", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--rounds", type=int, default=1)
    cli.add_argument(
        "--root-only", action="store_true", help="use the optimized transaction digest"
    )
    cli.add_argument("--smoke", action="store_true", help="check 128 blocks only")
    args = cli.parse_args()
    source = args.work.resolve()
    out = args.output.resolve()
    epochs = audit(source, FIRST, END)
    if epochs[0]["ancestor"] != INITIAL or epochs[-1]["tip"] != FINAL:
        raise ValueError("unexpected mainnet window")
    count = sum(r["blocks"] for r in epochs)
    if args.rounds < 1 or count != 638103:
        cli.error("invalid round or block count")
    out.mkdir(parents=True, exist_ok=False)
    for i in range(args.rounds):
        for enabled in [True, False] if i % 2 == 0 else [False, True]:
            label = "on" if enabled else "off"
            if shutil.disk_usage(out).free < 2**31:
                raise RuntimeError("insufficient disk space for run and swap")
            replay(
                args.binary.resolve(),
                source,
                out / f"{i}-{label}",
                enabled,
                128 if args.smoke else count,
                root_only=args.root_only,
            )
