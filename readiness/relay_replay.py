"""Replay the recorded payment layouts as valid, private chains through ChainDB."""

import argparse
from hashlib import sha256
from itertools import permutations
import json
import os
from pathlib import Path
import platform
import subprocess
import time
from tempfile import TemporaryDirectory

import cbor2

from integrated import (
    DATA,
    PRIMED_ORDER,
    check_genesis,
    match_plans,
    components,
    counters,
)
from integrated_report import payments
from forge_replay import setup, stake_root
from fork_compare import candidates
from fork_runner import once, check_environment, counters as placement, schedule
from fork_schedule import header
from linux_trial import digest
from long_sync import encode, read_cbor
from long_sync_report import payment_parts
from measure import h
from primed_report import audit as audit_live
from scheduled import command
from testnet import MODES, TX_ONLY, STAKE_ONLY, header_fields, read, write
from workload import EPOCH, K, SLOT

LIVE = DATA / "primed/live"
MAGICS = {v: k for k, v in MODES.items()}
COMPONENTS = {TX_ONLY: "tx", STAKE_ONLY: "stake"}
# At f=1 a disposable producer can sign every specified slot. Choose k
# to preserve both RUPD classifications for every block in this corpus.
REPLAY_K = 707
WINDOW = 4 * REPLAY_K
ORIGINAL_WINDOW = (4 * K * 100 + 98) // 99
LIMIT = 2 * WINDOW
PRIMARY = ("upstream", "repeat", "disabled", "enabled")
TRACE = ("off", "tx", "stake", "on")
BUILD = {
    "upstream": "stock",
    "repeat": "stock",
    "disabled": "candidate",
    "enabled": "candidate",
}
MODE = {k: "on" if k == "enabled" else "off" for k in PRIMARY}
CONFIG = (
    "config.json",
    "shelley-genesis.json",
    "byron-genesis.json",
    "alonzo-genesis.json",
    "conway-genesis.json",
    "dijkstra-genesis.json",
)


def classify(slot, window):
    return int(slot > window) + int(slot > 2 * window)


def layouts():
    audit_live(LIVE)
    txs = payments(LIVE)
    for i, arms in enumerate(PRIMED_ORDER):
        for arm in arms:
            name = f"{i}-{arm}"
            samples = read_cbor(LIVE, name)["samples"]
            plan, cursor = [], 0
            for sample in samples:
                slot, size = sample["slot"], sample["txs"]
                if slot >= EPOCH or classify(slot, WINDOW) != classify(
                    slot, ORIGINAL_WINDOW
                ):
                    raise ValueError("changed reward window or epoch")
                plan.append((slot, txs[cursor : cursor + size]))
                cursor += size
            if cursor != len(txs) or len(plan) != 130:
                raise ValueError("incomplete archived layout")
            yield name, plan


def boundary(plan, after):
    # An additional one-slot intervention on the last block, keeping
    # all 129 ancestors and the payment layout fixed.
    prefix = [(42 * i, batch) for i, (_, batch) in enumerate(plan[:-1])]
    return prefix + [(LIMIT + int(after), plan[-1][1])]


def design(index):
    # Four orders per layout balance both position and adjacent carryover.
    # Across the 24 layouts each permutation also occurs once per pass.
    base = list(permutations(PRIMARY))[index]
    for i in range(4):
        yield tuple(base[(i + j) % 4] for j in (0, 1, 3, 2))


def diagnostic_order(index):
    return list(permutations(TRACE))[index]


def body_parts(batch):
    ids, parts = payment_parts(batch)
    return ids, (sum(map(len, parts)), h(b"".join(map(h, parts)))), b"".join(parts)


def check_headers(plan, mode, signed, stake):
    parent = None
    for i, ((slot, batch), raw) in enumerate(zip(plan, signed, strict=True)):
        body, signature = cbor2.loads(raw)
        ids, component, parts = body_parts(batch)
        if (
            not signature
            or cbor2.dumps([body, signature]) != raw
            or body[:3] != [i, slot, parent]
            or tuple(body[6:8]) != component
            or body[10:] != header_fields(MAGICS[mode], slot, 0, ids, stake)
        ):
            raise ValueError(f"incorrect {mode} header at height {i}")
        parent = h(raw)
        yield slot, b"\x82\x07\x85" + raw + parts


def configs(root):
    return {
        mode: {file: (root / ("full-" + mode) / file).read_bytes() for file in CONFIG}
        for mode in TRACE
    }


def verify_configs(files, *, modes=TRACE, security_param=REPLAY_K):
    if set(files) != set(modes):
        raise ValueError("missing comparison network")
    base = settings = None
    for mode in modes:
        config = files[mode]
        if set(config) != set(CONFIG):
            raise ValueError("unexpected genesis file")
        # Use the existing digest verifier for each of the additional magics.
        check_genesis({mode: config}, modes={MAGICS[mode]: mode})
        g = json.loads(config["shelley-genesis.json"])
        byron = json.loads(config["byron-genesis.json"])
        magic = g.pop("networkMagic")
        if (
            magic != MAGICS[mode]
            or g["securityParam"] != security_param
            or g["activeSlotsCoeff"] != 1
            or g["epochLength"] != EPOCH
            or g["slotLength"] != SLOT
            or byron["protocolConsts"]["k"] != security_param
            or byron["protocolConsts"]["protocolMagic"] != magic
        ):
            raise ValueError("wrong private genesis settings")
        if base is not None and base != g:
            raise ValueError("different Shelley inputs")
        base = g
        # The private Byron networks have separate bootstrap keys. All
        # other genesis hashes and node options must match across modes.
        current = json.loads(config["config.json"])
        del current["ShelleyGenesisHash"], current["ByronGenesisHash"]
        if settings is not None and settings != current:
            raise ValueError("different node configuration")
        settings = current
    extra = base["extraConfig"]
    weights = {bytes.fromhex(k): 0 for k in extra["stakePools"]["data"]}
    for address, value in extra["initialFunds"]["data"].items():
        if len(address) == 114:
            pool = extra["stakeCredentials"]["data"][address[-56:]]
            weights[bytes.fromhex(pool)] += value
    if sorted(weights.values(), reverse=True) != read(DATA / "weights.json"):
        raise ValueError("wrong active weights")
    return stake_root(weights)


def schedule_digest(files, plan, mode, headers, stake):
    # Match fork_runner.schedule, including the exact block bytes supplied to ChainDB.
    result = sha256(arrivals(plan))
    for name in sorted(files[mode]):
        result.update(sha256(files[mode][name]).digest())
    for _, block in check_headers(plan, mode, headers, stake):
        result.update(block)
    return result.hexdigest()


def arrivals(plan):
    return "".join(f"{slot} {slot}\n" for slot, _ in plan).encode()


def forge(work, binary, plan, mode, target):
    folder = work / "payments"
    folder.mkdir(exist_ok=True)
    (folder / "slots").write_text("".join(f"{slot}\n" for slot, _ in plan))
    for slot, batch in plan:
        (folder / f"{slot}.cbor").write_bytes(
            b"\x9f"
            + b"".join(cbor2.dumps(cbor2.CBORTag(24, tx)) for tx in batch)
            + b"\xff"
        )
    origin = work / ("full-" + mode)
    with TemporaryDirectory(dir=work) as tmp:
        cmd = command(binary, work, origin, Path(tmp) / "db", len(plan))
        cmd[1:1] = ["--export-forks", target]
        subprocess.run(
            cmd, cwd=tmp, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True
        )
    for name in CONFIG:
        (target / name).write_bytes((origin / name).read_bytes())
    (target / "arrivals").write_bytes(arrivals(plan))
    signed = []
    for slot, batch in plan:
        raw = (target / f"{slot}.block").read_bytes()
        _, component, parts = body_parts(batch)
        _, encoded = header(raw, component)
        if raw[3 + len(encoded) :] != parts:
            raise ValueError("body bytes changed during forging")
        signed.append(encoded)
    return signed


def trials(index, cutoff=False):
    if cutoff:
        yield from (
            ("trace", mode)
            for mode in (("off", "on") if index % 2 == 0 else ("on", "off"))
        )
        return
    for order in design(index):
        yield from ((BUILD[label], label) for label in order)
    yield from (("trace", mode) for mode in diagnostic_order(index))


def cases():
    intervention = []
    for i, (name, plan) in enumerate(layouts()):
        yield name, plan, list(trials(i))
        if name.endswith("-upstream"):
            intervention.append(plan)
    for i, plan in enumerate(intervention):
        for late in [False, True] if i % 2 == 0 else [True, False]:
            name = f"{i}-" + ("late" if late else "deadline")
            yield name, boundary(plan, late), list(trials(i, True))


def frames(trace, plan, mode, diagnostic):
    # These 130-block chains end before 16 pools per block can exhaust
    # a 2,875-pool preparation. A missing interval would undercount work.
    if diagnostic and mode in ("stake", "on"):
        prepared = [
            s for _, _, s, label in trace["phases"] if label == "prepare.partial"
        ]
        if prepared != [s for s, _ in plan]:
            raise ValueError("incomplete stake preparation trace")
    if not diagnostic and trace["phases"]:
        raise ValueError("unexpected instrumentation in primary comparison")
    return list(
        candidates(
            trace,
            mode != "off",
            [(s, s, "extend") for s, _ in plan],
            marked=diagnostic,
            component=mode if mode in COMPONENTS.values() else "both",
        )
    )


def restore(target, files, plan, mode, signed, stake):
    """Recover the exact signed input from public records without a signing key."""
    target.mkdir()
    for name in CONFIG:
        (target / name).write_bytes(files[mode][name])
    (target / "arrivals").write_bytes(arrivals(plan))
    for slot, block in check_headers(plan, mode, signed, stake):
        (target / f"{slot}.block").write_bytes(block)


def capture(binaries, files, stake, work, plan, order, archived=None):
    modes = sorted({MODE.get(label, label) for _, label in order})
    with TemporaryDirectory(dir=work) as tmp:
        headers, schedules, runs = {}, {}, []
        for mode in modes:
            target = Path(tmp) / mode
            build = "trace" if mode in COMPONENTS.values() else "candidate"
            if archived is None:
                signed = forge(work, binaries[build], plan, mode, target)
            else:
                signed = archived["headers"][mode]
                restore(target, files, plan, mode, signed, stake)
            headers[mode] = signed
            key = schedule_digest(files, plan, mode, signed, stake)
            if key != schedule(target):
                raise ValueError("unexpected replay input")
            if archived is not None:
                recorded = {
                    r["schedule"] for r in archived["runs"] if r["mode"] == mode
                }
                if recorded != {key}:
                    raise ValueError("different archived block input")
            schedules[mode] = key
        for build, label in order:
            mode = MODE.get(label, label)
            source = Path(tmp) / mode
            diagnostic = build == "trace"
            key = schedule(source)
            if key != schedules[mode]:
                raise ValueError("replay input changed")
            with TemporaryDirectory(dir=work) as d:
                before = counters()
                start = time.monotonic_ns()
                record = once(
                    binaries[build], source, Path(d), require_phases=diagnostic
                )
                end = time.monotonic_ns()
                after = counters()
            frames(record, plan, mode, diagnostic)
            runs.append(
                dict(
                    label=label,
                    build=build,
                    mode=mode,
                    schedule=key,
                    start=start,
                    end=end,
                    before=before,
                    after=after,
                    **record,
                )
            )
    return dict(headers=headers, runs=runs)


def environment(args):
    os.sched_setaffinity(0, args.cpus)
    context = placement()
    check_environment(context)
    binaries = {key: getattr(args, key) for key in ("stock", "candidate", "trace")}
    plans = {key: read(getattr(args, key + "_plan")) for key in binaries}
    matched = match_plans(plans["stock"], plans["candidate"])
    if any(plans["trace"][k] != v for k, v in matched["toolchain"].items()):
        raise ValueError("different diagnostic toolchain")
    matched["trace"] = components(plans["trace"])
    host = dict(
        os=platform.system(),
        arch=platform.machine(),
        kernel=platform.release(),
        placement=context,
        binaries={k: digest(v) for k, v in binaries.items()},
        cli=digest(args.cli) if args.cli else None,
        archived=digest(args.archive / "SHA256SUMS") if args.archive else None,
    )
    return binaries, matched, host


def run(args):
    binaries, plans, host = environment(args)
    todo = list(cases())
    output, work = args.output, args.work

    def save(name, data):
        path = output / (name + ".cbor.gz")
        pending = path.with_suffix(".tmp")
        encode(pending, data)
        pending.replace(path)

    if not args.resume:
        work.mkdir(mode=0o700)
        output.mkdir()
        if args.cli:
            setup(args.cli, work, payments(LIVE)[0], k=REPLAY_K, components=COMPONENTS)
    files = read_cbor(args.archive, "configs") if args.archive else configs(work)
    stake = verify_configs(files)
    if args.resume:
        if (
            read(output / "host.json") != host
            or read_cbor(output, "components") != plans
            or read_cbor(output, "configs") != files
        ):
            raise ValueError("cannot resume with different builds, host or inputs")
    else:
        write(output / "host.json", host)
        save("components", plans)
        save("configs", files)
    for name, plan, order in todo:
        if args.resume and (output / (name + ".cbor.gz")).exists():
            continue
        print(name, "begin", flush=True)
        archived = read_cbor(args.archive, name) if args.archive else None
        data = capture(binaries, files, stake, work, plan, order, archived)
        save(name, data)
        print(name, len(data["runs"]), "done", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (
        "stock",
        "candidate",
        "trace",
        "stock_plan",
        "candidate_plan",
        "trace_plan",
        "work",
        "output",
    ):
        parser.add_argument(name, type=lambda s: Path(s).resolve())
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument(
        "--archive", type=Path, help="reuse the published signed blocks"
    )
    inputs.add_argument(
        "--cli", type=lambda s: Path(s).resolve(), help="generate fresh private chains"
    )
    parser.add_argument("--cpus", nargs=2, type=int, default=[0, 1])
    parser.add_argument("--resume", action="store_true")
    run(parser.parse_args())
