"""Make and audit a reusable set of signed private blocks without exporting keys."""

import argparse
import csv
import gzip
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess

import cbor2

from scheduled import COUNT, EPOCH, STEP, command, inspect, prepare, read, snapshots
from scheduled_report import check_chain
from long_sync import MODES, encode
from long_sync_report import payment_block
from wan_report import check_payments
from testnet import header_fields
from measure import h
from vectors import rows, u64


def plan():
    # Deliver a descendant before its parent. Once the parent arrives the
    # longer branch wins without a potentially mode-dependent tiebreak.
    i = 0
    while i < COUNT:
        slot = STEP * i
        if i and (i % 8 == 0 or slot // EPOCH > (slot - STEP) // EPOCH):
            yield slot - 1, slot - 1, "sibling"
            yield slot + STEP, slot - 1, "waiting"
            yield slot, slot + STEP, "switch"
            i += 2
        else:
            yield slot, slot, "extend"
            i += 1


def generate(synth, node, cli, work, out):
    prepare(cli, out.parent, work, modes=MODES)
    payments = [
        [
            tx.value
            for tx in cbor2.loads((work / "payments" / f"{i * STEP}.cbor").read_bytes())
        ]
        for i in range(1, COUNT - 1)
    ]
    out.mkdir()
    encode(out / "payments.cbor.gz", payments)
    for magic, mode in MODES.items():
        root = work / mode
        target = root / "edge"
        target.mkdir()
        db = target / "db"
        cmd = command(synth, work, root, db, COUNT)
        cmd[1:1] = ["--export-forks", target / "blocks"]
        with (target / "stdout").open("w") as log:
            subprocess.run(cmd, cwd=target, stdout=log, check=True)
        (db / "protocolMagicId").write_text(str(magic))
        chain = inspect(db, read(work / "ids.json"))
        _, weights = snapshots(node, cli, root, chain, magic)
        blocks = {
            s: (target / "blocks" / f"{s}.block").read_bytes() for s, _, _ in plan()
        }
        config = {p.name: p.read_bytes() for p in root.glob("*-genesis.json")}
        config["config.json"] = (root / "config.json").read_bytes()
        encode(
            out / f"{mode}.cbor.gz", dict(blocks=blocks, config=config, weights=weights)
        )
        print("Generated", mode, len(blocks), "blocks", flush=True)


def header(raw, component):
    stream = BytesIO(raw)
    if stream.read(3) != b"\x82\x07\x85":
        raise ValueError("unexpected disk encoding")
    body, sig = cbor2.load(stream)
    encoded = raw[3 : stream.tell()]
    if not sig or cbor2.dumps([body, sig]) != encoded:
        raise ValueError("unexpected header")
    sizes, hashes = [], []
    for _ in range(4):
        start = stream.tell()
        cbor2.load(stream)
        part = raw[start : stream.tell()]
        sizes.append(len(part))
        hashes.append(h(part))
    if (
        stream.read()
        or tuple(body[6:8]) != component
        or (sum(sizes), h(b"".join(hashes))) != component
    ):
        raise ValueError("different block body")
    return body, encoded


def audit(folder, dest=None):
    def load(name):
        return cbor2.loads(gzip.decompress((folder / f"{name}.cbor.gz").read_bytes()))

    signed = gzip.decompress((folder / "payments.cbor.gz").read_bytes())
    expected = [payment_block(p) for p in [[], *cbor2.loads(signed), []]]
    ids = [txs for txs, _ in expected]
    check_payments(signed, [[t.hex() for t in ts] for ts in ids[1:-1]])
    with (folder.parent / "traffic.csv").open() as file:
        counts = [int(r["transactions"]) for r in csv.DictReader(file)]
    if len(ids) != COUNT or list(map(len, ids[1:-1])) != counts:
        raise ValueError("wrong workload")
    reference = None
    output = {}
    for magic, mode in MODES.items():
        data = load(mode)
        raw = data["blocks"]
        if set(raw) != {s for s, _, _ in plan()}:
            raise ValueError("wrong block set")
        weights = data["weights"]
        if sorted(weights[0].values(), reverse=True) != read(
            folder.parent / "weights.json"
        ):
            raise ValueError("wrong initial distribution")
        if reference is not None and weights != reference:
            raise ValueError("different stake snapshots")
        reference = weights
        roots = {
            e: rows(4, [k + u64(v) for k, v in sorted(w.items())], sum(w.values()))
            for e, w in weights.items()
        }
        headers = [
            header(raw[i * STEP], body)[1] for i, (_, body) in enumerate(expected)
        ]
        _, summary = check_chain(
            dict(magic=magic, weights=weights, headers=headers), ids, magic
        )
        for slot, _, kind in plan():
            if kind != "sibling":
                continue
            i = (slot + 1) // STEP
            body, _ = header(raw[slot], expected[0][1])
            if tuple(body[:3]) != (i, slot, h(headers[i - 1])) or body[
                10:
            ] != header_fields(magic, slot, slot // EPOCH, [], roots[slot // EPOCH]):
                raise ValueError("invalid competing block")
        config = data["config"]
        permitted = {
            "config.json",
            *(
                f"{era}-genesis.json"
                for era in ("byron", "shelley", "alonzo", "conway", "dijkstra")
            ),
        }
        if not set(config) <= permitted:
            raise ValueError("unknown configuration")
        genesis = json.loads(config["shelley-genesis.json"])
        if (
            genesis["networkMagic"],
            genesis["epochLength"],
            genesis["securityParam"],
            genesis["activeSlotsCoeff"],
        ) != (magic, EPOCH, 700, 1):
            raise ValueError("unexpected genesis")
        arrivals = "".join(f"{slot} {tip}\n" for slot, tip, _ in plan())
        digest = sha256(arrivals.encode())
        for filename in sorted(config):
            digest.update(sha256(config[filename]).digest())
        for s, _, _ in plan():
            digest.update(raw[s])
        output[mode] = dict(**summary, schedule=digest.hexdigest(), arrivals=len(raw))
        if dest:
            base = dest / mode
            base.mkdir(parents=True)
            for k, v in config.items():
                (base / k).write_bytes(v)
            for s, block in raw.items():
                (base / f"{s}.block").write_bytes(block)
            (base / "arrivals").write_text(arrivals)
    return output


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument(
        "--generate", type=Path, nargs=4, metavar=("SYNTH", "NODE", "CLI", "WORK")
    )
    p.add_argument("--unpack", type=Path)
    args = p.parse_args()
    if args.generate:
        generate(*(t.resolve() for t in args.generate), args.folder)
    print(audit(args.folder, args.unpack))
