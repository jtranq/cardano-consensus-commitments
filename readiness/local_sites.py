"""Run the signed Plutus workload on three nodes in one swap-free Linux guest."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from candidate_network import MAINNET_OUTPUTS, ROLES, seed_outputs
from candidate_report import genesis_records
from candidate_sites import prepare, run
from cluster import ports, read, write
from integrated import PLACEMENT, environment, match_plans, node_plan
from integrated_report import verify_host
from links import link
from long_sync import encode, read_cbor
from sites_report import compare
from wan_clock import CLOCK_PORT

ROUTES = {"relay": ("near", 90.84, 0.17), "edge": ("far", 209.39, 2.53)}
ORDER = ("live", "control")
HEAP_MIB = 12288


def cluster(binary, cli, work, out):
    out.mkdir()
    genesis = seed_outputs(
        work / "network", MAINNET_OUTPUTS, stream=True, archive=out / "genesis.cbor.gz"
    )
    layout = PLACEMENT["live"]
    links = {}
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=3) as workers:
        address = dict(zip(ROLES, ports(3), strict=True))
        jobs = {}

        def launch(role, **options):
            job = workers.submit(
                run,
                binary,
                cli,
                work,
                out,
                role,
                HEAP_MIB,
                MAINNET_OUTPUTS,
                port=address[role],
                cpus=layout[role],
                shared_genesis=genesis,
                **options
            )
            jobs[job] = role

        launch("producer")
        for role, (route, delay, jitter) in ROUTES.items():

            def connect(target):
                return stack.enter_context(
                    link(target, delay, jitter, cpus=layout[route])
                )

            peer, links[role] = connect(address["producer"])
            # RTT probes use a separate socket with the same delay model.
            clock, _ = connect(CLOCK_PORT)
            launch(role, peer=peer, clock_index=clock - CLOCK_PORT)

        # Keep the producer serving the measured prefix while the edge
        # restores its snapshot and verifies the missing blocks.
        remaining = set(ROUTES)
        try:
            for job in as_completed(jobs):
                job.result()
                remaining.remove(jobs[job])
                if not remaining:
                    break
        finally:
            (work / "release").touch()
        for job in jobs:
            job.result()
    for stats in links.values():
        stats.pop("firstReadNs", None)
    write(out / "links.json", links)


def collect(folder, upstream, candidate, cli):
    folder.mkdir(parents=True)
    plans = match_plans(node_plan(upstream), node_plan(candidate))
    encode(folder / "components.cbor.gz", plans)
    binaries = dict(
        upstream=upstream / "honest",
        disabled=candidate / "honest",
        enabled=candidate / "honest",
    )
    host = environment(binaries, cli, "live")
    host["order"] = [list(ORDER)]
    write(folder / "host.json", host)
    with TemporaryDirectory() as scratch:
        previous = None
        for name in ORDER:
            work = Path(scratch) / name
            prepare(cli, work, 450, 10, repeat=previous)
            print("Starting", name, flush=True)
            cluster(
                binaries["enabled" if previous is None else "upstream"],
                cli,
                work,
                folder / name,
            )
            previous = work


def check_links(records):
    if set(records) != set(ROUTES):
        raise ValueError("missing simulated route")
    for role, (route, delay, jitter) in ROUTES.items():
        link = records[role]
        if not (
            link["targetRttMs"] == delay
            and link["oneWayJitterMs"] == jitter
            and link["mbps"] == 100
            and link["cpus"] == PLACEMENT["live"][route]
            and link["bytes"] > 0
            and link["writes"] > 0
        ):
            raise ValueError("incorrect or unused simulated link")


def match_integrated(folder, host, plans):
    for name in ("sync", "live"):
        previous = read(folder / name / "host.json")
        for field in (
            "cpu",
            "memKiB",
            "kernel",
            "python",
            "binaries",
            "versions",
            "cli",
        ):
            if previous[field] != host[field]:
                raise ValueError("changed test environment or binaries")
        if read_cbor(folder / name, "components") != plans:
            raise ValueError("changed component plan")


def verify(folder, regenerate=False, integrated=None):
    host = read(folder / "host.json")
    verify_host(host, "live", order=[ORDER])
    plans = read_cbor(folder, "components")
    if not plans["shared"] or plans["added"] != [
        "cardano-commitment-poc",
        "0.1.0.0",
        "lib",
        [],
        [],
    ]:
        raise ValueError("unexpected build plans")
    if integrated:
        match_integrated(integrated, host, plans)
    expected = {}
    for label, arm in zip(ORDER, ("enabled", "upstream"), strict=True):
        directory = folder / label
        check_links(read(directory / "links.json"))
        row = read(directory / "run.json")
        if (
            row["heapMiB"] != HEAP_MIB
            or row["node"] != host["binaries"][arm]
            or row["cli"] != host["cli"]
        ):
            raise ValueError("wrong binary or heap limit")
        expected[label + "/genesis"] = row["genesisHash"]
    if regenerate:
        records = genesis_records(
            folder, MAINNET_OUTPUTS, stream=True, paired=True, faults=False
        )
        if {k: v["hash"] for k, v in records.items()} != expected:
            raise ValueError("different initial funds or genesis")
    return compare(folder)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument(
        "--run", type=Path, nargs=3, metavar=("UPSTREAM", "CANDIDATE", "CLI")
    )
    parser.add_argument("--regenerate", action="store_true")
    parser.add_argument(
        "--integrated",
        type=Path,
        help="require the same builds and guest as the sync and live trials",
    )
    args = parser.parse_args()
    if args.run:
        collect(args.folder, *(p.resolve() for p in args.run))
    result = verify(args.folder, args.regenerate or bool(args.run), args.integrated)
    path = args.folder / "summary.json"
    if args.run:
        write(path, result)
    if result != read(path):
        raise ValueError("changed local Plutus comparison")
    print("Verified the paired Plutus chains, simulated links and snapshot recoveries")
