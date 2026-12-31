"""Compare stock, disabled and enabled Cardano nodes in a swap-free Linux guest."""

import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import itertools
import json
import os
from pathlib import Path
import platform
import subprocess
from tempfile import TemporaryDirectory
import time


from testnet import CONTROL, MAGIC, generate, populate, read, transfers, trial, write
from audit_network import chain
from linux_trial import digest
from long_sync import MODES, encode, measure, read_cbor, sources
from long_sync_report import payment_parts, verify
from measure import blocks, h, times
from workload import EPOCH, SLOT

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "results/readiness"
SIGNED = DATA / "fetch-timing"
ARMS = ("upstream", "disabled", "enabled")
# All six permutations balance position and the arm immediately preceding a run.
ORDER = tuple(itertools.permutations(ARMS))
# Preserve the three original arms' relative order. Each binary runs before
# each other binary in three rounds and after it in the other three.
PRIMED_ORDER = tuple(
    row[:i] + ("previous",) + row[i:]
    for row, i in zip(ORDER, (0, 1, 0, 2, 3, 3), strict=True)
)
DEMAND = 128
PLACEMENT = {
    "sync": dict(off=[0, 1], on=[2, 3], peer=[4, 5], proxy=[6], driver=[7]),
    "live": dict(
        producer=[0, 1], relay=[2, 3], edge=[4, 5], near=[6], far=[7], driver=[8]
    ),
}


def counters():
    memory = Path("/proc/meminfo").read_text().splitlines()
    swap = int(next(s for s in memory if s.startswith("SwapTotal:")).split()[1])
    if swap:
        raise ValueError("guest swap must be disabled")
    cpu = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
    vm = dict(row.split() for row in Path("/proc/vmstat").read_text().splitlines())
    return dict(
        swapKiB=swap,
        pswpin=int(vm["pswpin"]),
        pswpout=int(vm["pswpout"]),
        steal=cpu[-1],
        ticks=sum(cpu),
    )


def node_plan(build):
    linked = build / "honest.plan.json"
    # Earlier pilot builds left only the node plan in Cabal's cache.
    return read(linked if linked.exists() else build / "dist-newstyle/cache/plan.json")


def components(plan):
    # Ignore local paths and unit IDs that include the changed dependency graph.
    return sorted(
        [
            row["pkg-name"],
            row["pkg-version"],
            row.get("component-name", ""),
            sorted(k for k, v in row.get("flags", {}).items() if v),
            sorted(k for k, v in row.get("flags", {}).items() if not v),
        ]
        for row in plan["install-plan"]
    )


def match_plans(upstream, candidate):
    fields = ("compiler-id", "cabal-version", "cabal-lib-version", "os", "arch")
    if any(upstream[k] != candidate[k] for k in fields):
        raise ValueError("different compiler, platform or build tool")
    entries = components(upstream)
    library = ["cardano-commitment-poc", "0.1.0.0", "lib", [], []]
    if library in entries or sorted([*entries, library]) != components(candidate):
        raise ValueError("different package versions, components or flags")
    return dict(
        toolchain={k: upstream[k] for k in fields}, shared=entries, added=library
    )


def environment(binaries, cli, workload):
    allowed = sorted(os.sched_getaffinity(0))
    roles = PLACEMENT[workload]
    if not set(itertools.chain.from_iterable(roles.values())) <= set(allowed):
        raise ValueError("insufficient available guest CPUs")
    os.sched_setaffinity(0, roles["driver"])
    return dict(
        workload=workload,
        order=ORDER,
        placement=roles,
        allowed=allowed,
        cpu=next(
            s.split(":", 1)[1].strip()
            for s in Path("/proc/cpuinfo").read_text().splitlines()
            if s.startswith("model name")
        ),
        memKiB=int(Path("/proc/meminfo").read_text().splitlines()[0].split()[1]),
        kernel=platform.release(),
        python=platform.python_version(),
        binaries={k: digest(v) for k, v in binaries.items()},
        cli=digest(cli),
        versions={
            k: subprocess.check_output([v, "--version"], text=True).strip()
            for k, v in binaries.items()
        },
    )


def check_genesis(configs, *, modes=MODES):
    for magic, mode in modes.items():
        files = configs[mode]
        config = json.loads(files["config.json"])
        if json.loads(files["shelley-genesis.json"])["networkMagic"] != magic:
            raise ValueError("genesis belongs to another network")
        for era in ("Byron", "Shelley", "Alonzo", "Conway", "Dijkstra"):
            name = era.lower() + "-genesis.json"
            raw = files[name]
            if era == "Byron":
                raw = json.dumps(
                    json.loads(raw), sort_keys=True, separators=(",", ":")
                ).encode()
            if (
                config[era + "GenesisFile"] != name
                or config[era + "GenesisHash"] != h(raw).hex()
            ):
                raise ValueError("wrong genesis file or digest")


def restore(work):
    """Restore the original signed blocks without regenerating any keys or signatures."""
    verify(SIGNED)
    configs = read_cbor(DATA / "integrated", "genesis")
    check_genesis(configs)
    batches = [[], *read_cbor(SIGNED, "payments"), []]
    for magic, mode in MODES.items():
        root = work / mode
        db = root / "edge/db"
        (db / "immutable").mkdir(parents=True)
        (db / "volatile").mkdir()
        (db / "protocolMagicId").write_text(str(magic))
        for name in (
            "config",
            "byron-genesis",
            "shelley-genesis",
            "alonzo-genesis",
            "conway-genesis",
            "dijkstra-genesis",
        ):
            file = name + ".json"
            (root / file).write_bytes(configs[mode][file])
        with (db / "volatile/blocks-0.dat").open("xb") as f:
            for header, batch in zip(read_cbor(SIGNED, mode), batches, strict=True):
                _, parts = payment_parts(batch)
                f.write(b"\x82\x07\x85" + header + b"".join(parts))


def cold(stack, binaries, cli, work, output):
    restore(work)
    roles = PLACEMENT["sync"]
    # Both sources run the same candidate. Only the receiver binary varies
    # between the upstream and disabled runs on the legacy chain.
    # Initial selection holds the entire reconstructed volatile fragment.
    # Only the untimed sources need a larger heap and startup allowance.
    ready = sources(
        stack,
        binaries["enabled"],
        cli,
        work,
        SIGNED,
        roles,
        heap_mib=4096,
        startup_timeout=180,
    )

    def collect(index, arm):
        root, magic, port, keys, stake = ready["on" if arm == "enabled" else "off"]
        ledger = {}
        result, times = measure(
            binaries[arm], cli, root, magic, port, keys, "near", roles, ledger=ledger
        )
        if result["stakeRoot"] != stake:
            raise ValueError("unexpected final stake")
        encode(output / f"{index}-{arm}.cbor.gz", [times, ledger["push"]])
        return result

    return collect


def producer_clock(root, samples, headers, setup_us):
    """Retain microsecond offsets from genesis, including work before forging."""
    genesis = read(root / "byron-genesis.json")["startTime"]
    zero = datetime.fromtimestamp(genesis, timezone.utc)
    traces = times(
        root / "producer/events.jsonl",
        {
            "StartedOpeningLgrDB": lambda e: 0,
            "OpenedLgrDB": lambda e: 0,
            "OpenedDB": lambda e: 0,
            "TraceForgingMempoolSnapshot": lambda e: e["slot"],
            "TraceForgedBlock": lambda e: e["block"],
        },
    )

    def offset(kind, key=0):
        return round((traces[kind][key] - zero).total_seconds() * 1_000_000)

    return dict(
        setup=setup_us - genesis * 1_000_000,
        ledgerOpen=offset("StartedOpeningLgrDB"),
        ledgerReady=offset("OpenedLgrDB"),
        ready=offset("OpenedDB"),
        slotUs=round(SLOT * 1_000_000),
        stamps=[
            [
                offset("TraceForgingMempoolSnapshot", row["slot"]),
                offset("TraceForgedBlock", h(raw).hex()),
            ]
            for row, raw in zip(samples, headers, strict=True)
        ],
    )


def live(stack, binaries, cli, work, output):
    seeds = {MAGIC: work / "seed", CONTROL: work / "legacy"}
    for magic, folder in seeds.items():
        generate(cli, folder, magic=magic)
    seed = seeds[MAGIC]
    weights = read(DATA / "weights.json")
    details = populate(seed, weights)
    batches = transfers(cli, seed, details, DATA / "traffic.csv", DEMAND)
    encode(output / "payments.cbor.gz", [[p.tx for p in b] for b in batches])

    def collect(index, arm):
        magic = MAGIC if arm in ("enabled", "previous") else CONTROL
        root = work / f"{index}-{arm}"
        setup_us = time.time_ns() // 1000
        rec = trial(
            binaries[arm],
            cli,
            seed,
            seeds[magic],
            root,
            weights,
            batches,
            magic,
            index,
            placement=PLACEMENT["live"],
        )
        samples = rec.pop("samples")
        rec["chain"] = chain(root, samples, magic, EPOCH)
        headers = sorted(blocks(root / "producer/db"), key=lambda block: block[1][0])
        raw = [b[2] for b in headers[: len(samples)]]
        timing = {}
        if "previous" in binaries:
            timing["clock"] = producer_clock(root, samples, raw, setup_us)
        # Export only public headers and weights. The signing keys stay in the temporary directory.
        active = {
            int(e): {bytes.fromhex(k): v["stakeSet"] for k, v in snap["pools"].items()}
            for e, snap in read(root / "snapshots.json").items()
        }
        encode(
            output / f"{index}-{arm}.cbor.gz",
            dict(
                samples=samples,
                headers=raw,
                **timing,
                active=active,
            ),
        )
        return rec

    return collect


def run(args):
    output = args.output.resolve()
    args.work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True)
    plans = match_plans(node_plan(args.upstream), node_plan(args.candidate))
    binaries = dict(
        upstream=(args.upstream / "honest").resolve(),
        disabled=(args.candidate / "honest").resolve(),
        enabled=(args.candidate / "honest").resolve(),
    )
    order = ORDER
    if args.previous:
        if args.workload != "live":
            raise ValueError("the four-arm comparison requires live forging")
        previous = match_plans(node_plan(args.upstream), node_plan(args.previous))
        if plans != previous:
            raise ValueError("previous build used different dependencies")
        binaries["previous"] = (args.previous / "honest").resolve()
        order = PRIMED_ORDER
    encode(output / "components.cbor.gz", plans)
    cli = args.cli.resolve()
    host = environment(binaries, cli, args.workload)
    host["order"] = order
    if args.previous and len(set(host["binaries"].values())) != 3:
        raise ValueError("expected distinct upstream, previous and revised binaries")
    if host["binaries"]["upstream"] == host["binaries"]["enabled"]:
        raise ValueError("upstream and candidate must be separate executables")
    write(output / "host.json", host)
    counters()
    with TemporaryDirectory(dir=args.work.resolve()) as folder, ExitStack() as stack:
        collect = {"sync": cold, "live": live}[args.workload](
            stack, binaries, cli, Path(folder), output
        )
        runs = []
        for index, order in enumerate(order):
            for arm in order:
                print(args.workload, index, arm, flush=True)
                before = counters()
                row = collect(index, arm)
                after = counters()
                runs.append(
                    dict(index=index, arm=arm, before=before, after=after, **row)
                )
                write(output / "runs.json", runs)
                if any(before[k] != after[k] for k in ("pswpin", "pswpout")):
                    raise RuntimeError("guest paging detected")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workload", choices=PLACEMENT)
    for name in ("upstream", "candidate"):
        parser.add_argument(
            name, type=Path, help="build directory containing honest and the Cabal plan"
        )
    for name in ("cli", "work", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument(
        "--previous", type=Path, help="also measure the previous enabled live build"
    )
    run(parser.parse_args())
