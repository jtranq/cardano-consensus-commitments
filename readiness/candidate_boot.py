"""Exercise a full-sized private genesis on Linux before starting the network."""

import argparse
from pathlib import Path
import platform
from tempfile import TemporaryDirectory
import time

from candidate_network import MAINNET_OUTPUTS, sample_outputs, seed_outputs
from cluster import MAGIC, generate, node, ports, read, write
from integrated import DATA, counters
from linux_trial import digest
from workload import network, populate


def headroom():
    with Path("/proc/meminfo").open() as stream:
        return next(
            int(line.split()[1]) for line in stream if line.startswith("MemAvailable:")
        )


def boot(binary, cli, work, heap, count, stream=False):
    seed = work / "seed"
    root = work / "network"
    generate(cli, seed)
    weights = read(DATA / "weights.json")
    populate(seed, weights)
    network(seed, seed, root, MAGIC)
    key = seed_outputs(root, count, stream=stream)
    print("Generated", count, "outputs", flush=True)
    usage = {}
    before = counters()
    available = headroom()
    start = time.monotonic()
    with node(
        binary,
        seed,
        root,
        "validator",
        ports(1)[0],
        [],
        heap_mib=heap,
        startup_timeout=1800,
        usage=usage,
        shutdown_timeout=240,
    ) as log:
        socket = time.monotonic()
        markers = list(sample_outputs(cli, log, count, weights))
        loaded = time.monotonic()
        ready = headroom()
    after = counters()
    if any(before[k] != after[k] for k in ("pswpin", "pswpout")):
        raise RuntimeError("guest swap activity")
    return dict(
        count=count,
        genesisHash=key,
        markers=markers,
        node=digest(binary),
        cli=digest(cli),
        heapMiB=heap,
        bootToSocketSeconds=socket - start,
        bootToQuerySeconds=loaded - start,
        beforeKiB=available,
        readyKiB=ready,
        peakKiB=usage["validator"].ru_maxrss,
        before=before,
        after=after,
        machine=platform.machine(),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("binary", "cli", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--heap-mib", type=int, required=True)
    parser.add_argument("--outputs", type=int, default=MAINNET_OUTPUTS)
    parser.add_argument("--work", type=Path)
    parser.add_argument("--stream", action="store_true")
    args = parser.parse_args()
    if args.work:
        args.work.mkdir(mode=0o700)
    with TemporaryDirectory() as tmp:
        result = boot(
            args.binary.resolve(),
            args.cli.resolve(),
            (args.work or Path(tmp)).resolve(),
            args.heap_mib,
            args.outputs,
            args.stream,
        )
    write(args.output, result)
    print(
        "Verified",
        result["count"],
        "outputs by sampling",
        len(result["markers"]),
        "markers",
    )
