"""Cold catch-up against two signed chain sources on a separate Linux host."""

import argparse
from contextlib import ExitStack
from pathlib import Path
import shutil
import time

from long_sync import (
    BLOCKS,
    MODES,
    audit,
    encode,
    environment,
    forge,
    h,
    measure,
    read_cbor,
    read,
    sources,
    sync_order,
    write,
)
from sync_affinity import observation, pin
from wan_clock import probe, server

LISTEN = {"off": 24300, "on": 24301}
# The tunnel supplies propagation delay. Keep the earlier WAN bandwidth cap.
PATHS = {"near": (0.01, 0), "far": (0.01, 0)}


def prepare(synth, binary, cli, fixture, work, output):
    forge(synth, cli, fixture, work, output)
    audit(binary, cli, work, output)
    shared = work / "shared"
    shared.mkdir()
    for mode in LISTEN:
        target = shared / mode
        target.mkdir()
        for filename in (
            "config.json",
            "byron-genesis.json",
            "shelley-genesis.json",
            "alonzo-genesis.json",
            "conway-genesis.json",
            "dijkstra-genesis.json",
        ):
            path = work / mode / filename
            if path.exists():
                shutil.copyfile(path, target / filename)
        encode(shared / f"{mode}.cbor.gz", [h(raw) for raw in read_cbor(output, mode)])


def serve(synth, binary, cli, work, output, cpus):
    host = environment(synth, binary, cli)
    plan = pin(cpus)
    ready = work / "shared/ready.json"
    if ready.exists():
        raise FileExistsError("source already prepared")
    with ExitStack() as stack:
        stack.enter_context(server(0))
        entries = sources(
            stack, binary, cli, work, output, plan["roles"], listen=LISTEN
        )
        expected = {
            m: dict(tip=keys[-1], stakeRoot=stake)
            for m, (_, _, _, keys, stake) in entries.items()
        }
        write(ready, expected)
        before = observation()
        deadline = time.monotonic() + 7200
        while not (work / "done").exists():
            if time.monotonic() > deadline:
                raise TimeoutError("waiting for receivers")
            time.sleep(1)
        after = observation()
    write(
        output / "source.json",
        dict(host=host, plan=plan, before=before, after=after, expected=expected),
    )


def receive(binary, cli, work, output, cpus, index, trace_fetch=False):
    from linux_trial import digest
    import platform

    trial, role, mode = list(sync_order())[index]
    actual = "off" if mode == "repeat" else mode
    magic = next(m for m, name in MODES.items() if name == actual)
    output.mkdir(exist_ok=True)
    key = f"{trial}-{role}-{mode}"
    path = output / f"{key}.json"
    if path.exists():
        raise FileExistsError("duplicate trial")
    host = dict(
        plan=pin(cpus),
        kernel=platform.release(),
        cpu=next(
            s.split(":", 1)[1].strip()
            for s in Path("/proc/cpuinfo").read_text().splitlines()
            if s.startswith("model name")
        ),
        nodeSha256=digest(binary),
        cliSha256=digest(cli),
    )
    info = output / f"{role}.json"
    if info.exists() and read(info) != host:
        raise ValueError("receiver hardware or build changed")
    write(info, host)
    keys = [v.hex() for v in read_cbor(work, actual)]
    expected = read(work / "ready.json")[actual]
    if len(keys) != BLOCKS or keys[-1] != expected["tip"]:
        raise ValueError("unexpected source headers")
    before = observation()
    clocks = probe(0)
    trace = {} if trace_fetch else None
    rec, times = measure(
        binary,
        cli,
        work / actual,
        magic,
        LISTEN[actual],
        keys,
        role,
        host["plan"]["roles"],
        paths=PATHS,
        trace=trace,
    )
    if rec["stakeRoot"] != expected["stakeRoot"] or not times[-1]:
        raise ValueError("peer did not reconstruct source")
    rec.update(
        trial=trial,
        role=role,
        mode=mode,
        before=before,
        after=observation(),
        probe=clocks,
    )
    encode(output / f"{key}.cbor.gz", times)
    if trace_fetch:
        encode(output / f"{key}-fetch.cbor.gz", trace)
    write(path, rec)
    print(key, rec["elapsedUs"], times.count(None), flush=True)


def export_tip(work, output):
    """Keep the final relay header for a diagnostic if a trial fails convergence."""
    from wan import canonical

    record = read(work / "worker.json")
    key, body, raw, ids = canonical(work / "relay/db", record["tip"])[-1]
    write(
        output,
        dict(
            hash=key,
            header=raw.hex(),
            txids=[k.hex() for k in ids],
            height=body[0],
            slot=body[1],
            epoch=body[1] // record["epochSlots"],
            headerBytes=len(raw),
            bodyBytes=body[6],
            root=body[10].hex() if body[10:] else "",
        ),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    tip = commands.add_parser("export-tip")
    tip.add_argument("work", type=Path)
    tip.add_argument("output", type=Path)
    tip.set_defaults(fn=export_tip)
    for fn in (prepare, serve, receive):
        sub = commands.add_parser(fn.__name__)
        if fn != receive:
            sub.add_argument("synth", type=Path)
        sub.add_argument("binary", type=Path)
        sub.add_argument("cli", type=Path)
        if fn == prepare:
            sub.add_argument("fixture", type=Path)
        sub.add_argument("work", type=Path)
        sub.add_argument("output", type=Path)
        if fn != prepare:
            sub.add_argument("--cpus", type=int, nargs=8, required=True)
        if fn == receive:
            sub.add_argument("--trace-fetch", action="store_true")
            sub.add_argument("index", type=int, choices=range(len(list(sync_order()))))
        sub.set_defaults(fn=fn)
    args = vars(parser.parse_args())
    args.pop("command")
    fn = args.pop("fn")
    fn(**{k: v.resolve() if isinstance(v, Path) else v for k, v in args.items()})
