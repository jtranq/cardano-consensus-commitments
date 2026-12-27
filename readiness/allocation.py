"""Measure validation allocation on the archived straight and competing chains."""

import argparse
from itertools import permutations
from pathlib import Path
import platform
from tempfile import TemporaryDirectory
import time

from encoding import swaps
from fork_compare import candidates
from fork_runner import once, schedule
from fork_schedule import audit as fork_inputs, plan as fork_plan
from integrated import DATA, components
from linux_trial import digest
from long_sync import encode, read_cbor
from relay_replay import layouts, restore, schedule_digest, verify_configs
from testnet import read, write

RELAY = DATA / "relay"
FORKS = DATA / "fork-replay"
BUILDS = ("primed", "lean")
MODES = ("off", "on")
ARMS = tuple((b, m) for b in BUILDS for m in MODES)


def orders(i):
    # Each predecessor and position occurs once within the four passes.
    order = list(permutations(ARMS))[i]
    for j in range(4):
        yield tuple(order[(j + k) % 4] for k in (0, 1, 3, 2))


def inputs(dest=None):
    files = read_cbor(RELAY, "configs")
    stake = verify_configs(files)
    for name, plan in layouts():
        if dest:
            (dest / name).mkdir()
        archive = read_cbor(RELAY, name)
        keys = {}
        for mode in MODES:
            signed = archive["headers"][mode]
            key = schedule_digest(files, plan, mode, signed, stake)
            if {r["schedule"] for r in archive["runs"] if r["mode"] == mode} != {key}:
                raise ValueError("different signed relay input")
            if dest:
                restore(dest / name / mode, files, plan, mode, signed, stake)
            keys[mode] = key
        yield (
            name,
            keys,
            [(slot, slot, "extend") for slot, _ in plan],
            [len(batch) for _, batch in plan],
        )
    fork = fork_inputs(FORKS, dest / "forks" if dest else None)
    yield "forks", {k: r["schedule"] for k, r in fork.items()}, list(fork_plan()), None


def rows(trace, arrivals):
    if trace["phases"]:
        raise ValueError("unexpected phase instrumentation")
    points = list(candidates(trace, trace["mode"] == "on", arrivals, marked=False))
    if len(points) not in (130, 1026):
        raise ValueError("wrong validation count")
    return points


def build_info(path):
    plan = read(path)
    keys = ("compiler-id", "cabal-version", "cabal-lib-version", "os", "arch")
    return dict(toolchain={k: plan[k] for k in keys}, packages=components(plan))


def run(out, old, new, old_plan, new_plan):
    shared = build_info(old_plan)
    if shared != build_info(new_plan):
        raise ValueError("different compilers, packages or flags")
    binaries = {"primed": old, "lean": new}
    host = dict(
        os=platform.system(),
        arch=platform.machine(),
        kernel=platform.release(),
        binaries={k: digest(v) for k, v in binaries.items()},
    )
    if len(set(host["binaries"].values())) != 2:
        raise ValueError("identical binaries")
    out.mkdir()
    write(out / "host.json", host)
    encode(out / "components.cbor.gz", shared)
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        for i, (name, keys, arrivals, _) in enumerate(inputs(root)):
            records = []
            for j, order in enumerate(orders(i % 24)):
                for build, mode in order:
                    source = root / name / mode
                    if schedule(source) != keys[mode]:
                        raise ValueError("schedule changed")
                    with TemporaryDirectory(dir=tmp) as work:
                        before = swaps()
                        start = time.monotonic_ns()
                        trace = once(
                            binaries[build], source, Path(work), require_phases=False
                        )
                        trace.update(
                            build=build,
                            mode=mode,
                            passIndex=j,
                            startedNs=start,
                            before=before,
                            after=swaps(),
                            schedule=keys[mode],
                        )
                    rows(trace, arrivals)
                    records.append(trace)
            encode(out / (name + ".cbor.gz"), records)
            print(name, len(records), "runs complete", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("primed", type=Path)
    parser.add_argument("lean", type=Path)
    parser.add_argument("primed_plan", type=Path)
    parser.add_argument("lean_plan", type=Path)
    args = parser.parse_args()
    run(*(v.resolve() for v in vars(args).values()))
