"""Recheck a private script workload and commitments from retained public inputs."""

import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import cbor2
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from candidate_network import (
    DATA,
    DEMAND,
    MAINNET_OUTPUTS,
    ROLES,
    START,
    STOP,
    probes,
    seed_outputs,
)
from cluster import CONTROL, MAGIC, PAYMENT, read, write
from integrated_report import signed_blocks
from long_sync import read_cbor
from script_workload import ADDRESS, ANSWER, COLLATERAL, FEE, SCRIPT, TRAFFIC, integrity
from workload import digest


def unpack(tx):
    body, witness, valid, aux = cbor2.loads(tx)
    (pair,) = witness[0]
    public, signature = pair
    txid = digest(cbor2.dumps(body))
    Ed25519PublicKey.from_public_bytes(public).verify(signature, txid)
    if (
        valid is not True
        or body[2] != FEE
        or (body.get(7) != (digest(cbor2.dumps(aux)) if aux is not None else None))
    ):
        raise ValueError("unexpected fee, metadata or validity flag")
    return body, witness, txid, b"\x60" + digest(public, 28)


def check_script(body, witness, model, collateral, answer):
    key, redeem = integrity(answer, model)
    if (
        body[11] != key
        or body[13] != {(collateral, 2)}
        or witness[5] != redeem
        or witness[6] != {SCRIPT}
    ):
        raise ValueError("wrong script, collateral, redeemer or integrity hash")


def inspect_payments(data, *, limit=DEMAND, delegated=True):
    batches = data["payments"]
    with TRAFFIC.open() as src:
        counts = [int(r["transactions"]) for r in csv.DictReader(src)]
    if len(batches) != limit or list(map(len, batches)) != counts[:limit]:
        raise ValueError("workload differs from the mainnet demand sample")
    model = data["model"]
    previous = wallet = remaining = collateral = None
    deposits = set()
    scripts = 0
    transactions = []
    for batch in batches:
        for j, raw in enumerate(batch):
            body, witness, txid, signer = unpack(raw)
            outputs = body[1]
            i = len(transactions)
            if i == 0:
                previous = digest(signer)
                wallet = signer
                collateral = txid
                if outputs[2] != {0: signer, 1: COLLATERAL}:
                    raise ValueError("wrong collateral output")
                remaining = outputs[0][1] + PAYMENT + FEE
            if signer != wallet or body[0] != {(previous, 0)}:
                raise ValueError("broken payment dependency")
            if i % 4 == 1:
                check_script(body, witness, model, collateral, ANSWER)
                scripts += 1
                if i == 1 and limit == DEMAND:
                    wrong, w, _, key = unpack(data["bad"])
                    check_script(wrong, w, model, collateral, 0)
                    # The shorter wrong answer also changes the padding length
                    # and its auxiliary data hash. Both hashes were checked above.
                    if key != signer or {**wrong, 7: body[7], 11: body[11]} != body:
                        raise ValueError(
                            "negative transaction has different spending terms"
                        )
            elif set(witness) != {0} or {11, 13} & body.keys():
                raise ValueError("unexpected script spend")
            remaining -= FEE
            if j == 0:
                address = outputs[1][0]
                valid_target = len(address) == 57 if delegated else address == wallet
                if not valid_target or outputs[1][1] != PAYMENT:
                    raise ValueError("missing stake payment")
                if delegated:
                    deposits.add(txid)
                remaining -= PAYMENT
            change = {0: wallet, 1: remaining}
            if i % 4 == 0:
                change.update({0: ADDRESS, 2: [1, cbor2.CBORTag(24, b"\x00")]})
            if outputs[0] != change or len(outputs) != 1 + (j == 0) + (i == 0):
                raise ValueError("unexpected transaction outputs")
            previous = txid
            transactions.append(raw)
    return transactions, scripts, deposits


def check_rejection(item, missing):
    if (
        item["error"] != "InvalidCommitment"
        or (item["rejectedHeight"], item["adopted"]) != (0, 0)
        or item["fields"] != (10 if missing else 11)
        or len(bytes.fromhex(item["expected"])) != 32
        or (item["supplied"] is None) != missing
        or (not missing and len(bytes.fromhex(item["supplied"])) != 32)
        or item["expected"] == item["supplied"]
    ):
        raise ValueError("missing invalid commitment rejection")


def verify_fork(folder, live):
    from candidate_faults import BATCHES
    from divergence import EPOCH as fork_epoch, K
    from forge_replay import stake_root
    from long_sync_report import payment_block
    from measure import combine, h, trie

    record = read(folder / "faults.json")
    if (
        any(record[k] != live[k] for k in ("node", "cli", "genesisOutputs", "heapMiB"))
        or len({record[k] for k in ("node", "stock", "incompatible")}) != 3
    ):
        raise ValueError("different candidate, scale or invalid fixtures")
    for kind in ("missing", "wrong"):
        check_rejection(record[kind], kind == "missing")
    data = read_cbor(folder, "fork")
    info = record["fork"]
    summaries = {}
    with TRAFFIC.open() as stream:
        counts = [int(r["transactions"]) for r in csv.DictReader(stream)][:BATCHES]
    first = data["initial"]
    start = stake_root(first)
    for role, tip, root in [
        ("short", "discarded", "discardedStakeRoot"),
        ("long", "recovered", "recoveredStakeRoot"),
    ]:
        arm = data[role]
        final = stake_root(arm["final"])
        raw = arm["payments"]
        batches = []
        pos = 0
        for n in counts:
            batches.append(raw[pos : pos + n])
            pos += n
        if pos != len(raw):
            raise ValueError("unexpected branch payments")
        _, scripts, deposits = inspect_payments(
            dict(model=data["model"], payments=batches),
            limit=BATCHES,
            delegated=role == "short",
        )
        cursor = 0
        parent = None
        last_slot = -1
        for height, (header, n) in enumerate(
            zip(arm["headers"], arm["counts"], strict=True)
        ):
            body, signature = cbor2.loads(header)
            slot = body[1]
            epoch = slot // fork_epoch
            stake = start if epoch < 2 else final
            ids, parts = payment_block(raw[cursor : cursor + n])
            if (
                body[:3] != [height, slot, parent]
                or slot <= last_slot
                or not signature
                or cbor2.dumps([body, signature]) != header
                or n < 0
                or n != len(ids)
                or (n and epoch != 0)
                or tuple(body[6:8]) != parts
                or body[10:] != [combine(MAGIC, slot, epoch, trie(ids), stake)]
            ):
                raise ValueError("invalid signed fork or branch workload")
            cursor += n
            parent = h(header)
            last_slot = slot
        if (
            cursor != len(raw)
            or last_slot // fork_epoch != 2
            or final.hex() != info[root]
            or info[tip] != dict(hash=parent.hex(), slot=last_slot, block=height)
        ):
            raise ValueError("fork tip or stake root changed")
        summaries[role] = dict(
            blocks=height + 1,
            transactions=cursor,
            plutusV2Spends=scripts,
            stakePayments=len(deposits),
        )
    short, long = data["short"], data["long"]
    common = next(
        i for i, (a, b) in enumerate(zip(short["headers"], long["headers"])) if a != b
    )
    delta = sum(short["final"].values()) - sum(long["final"].values())
    depth = len(short["headers"]) - common
    if (
        not common
        or not 0 < depth <= K
        or info["epochLength"] != fork_epoch
        or info["rollbackBlocks"] != depth
        or cbor2.loads(short["headers"][common - 1])[0][1] != info["commonSlot"]
        or summaries["short"]["blocks"] >= summaries["long"]["blocks"]
        or info["activeStakeDifference"] != delta
        or delta != PAYMENT * summaries["short"]["stakePayments"]
        or not info["matchedAfterRestart"]
        or first != long["final"]
        or info["removedPayment"] != unpack(short["payments"][0])[2].hex()
    ):
        raise ValueError("incorrect rollback depth, stake change or restart")
    return dict(
        branches=summaries,
        rollbackBlocks=depth,
        stakeChangeLovelace=delta,
        tip=info["recovered"]["hash"],
    )


def genesis_records(folder, count, *, stream=False, paired=False, faults=True):
    records = {}
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        write(root / "config.json", {})
        for name in (
            "live/genesis",
            *(["control/genesis"] if paired else []),
            *(["faults/initial", "faults/missing", "faults/wrong"] if faults else []),
        ):
            template = read_cbor(folder, name)
            genesis = root / "shelley-genesis.json"
            write(genesis, template)
            key = seed_outputs(root, count, stream=stream)
            payload = root / "funds.json" if stream else genesis
            # Count the emitted 2 ADA allocations independently of the
            # generator. The archived templates have no such allocations.
            pattern = b'":2000000,'
            encoded = json.dumps(template, separators=(",", ":")).encode()
            funds = template["extraConfig"]["initialFunds"]["data"]
            if pattern in encoded or b'":2000000}' in encoded:
                raise ValueError("template contains the dormant amount")
            with payload.open("rb") as f:
                pending = b""
                n = 0
                while block := f.read(1024 * 1024):
                    block = pending + block
                    n += block.count(pattern) + block.count(b'":2000000}')
                    pending = block[1 - len(pattern) :]
            if not n or n + len(funds) != count:
                raise ValueError("incorrect number of populated outputs")
            records[name] = dict(hash=key, bytes=payload.stat().st_size, outputs=count)
    return records


def check_genesis(folder, *, paired=False):
    live = read(folder / "live/run.json")
    faults = read(folder / "faults/faults.json")
    expected = {
        "live/genesis": live["genesisHash"],
        "faults/initial": read_cbor(folder / "faults", "fork")["genesis"],
        "faults/missing": faults["missing"]["genesis"],
        "faults/wrong": faults["wrong"]["genesis"],
    }
    if paired:
        expected["control/genesis"] = read(folder / "control/run.json")["genesisHash"]
    generated = genesis_records(
        folder, live["genesisOutputs"], stream=paired, paired=paired
    )
    if {k: r["hash"] for k, r in generated.items()} != expected:
        raise ValueError("genesis templates do not match the tested networks")


def verify_chain(run, data, *, upstream=False):
    txs, scripts, deposits = inspect_payments(data)
    samples, active = data["samples"], data["active"]
    record = run["chain"]
    # CONTROL selects the ten-field layout in the offline checker. The
    # upstream binary never signs a commitment, even on the same magic.
    signed_blocks(
        record, active, data["headers"], samples, txs, CONTROL if upstream else MAGIC
    )
    if not {0, 1, 2} <= active.keys() or active[0] != active[1]:
        raise ValueError("missing or unexpected stake rotation")
    first = sum(s["txs"] for s in samples if s["epoch"] == 0)
    paid = sum(
        digest(cbor2.dumps(cbor2.loads(tx)[0])) in deposits for tx in txs[:first]
    )
    delta = sum(active[2].values()) - sum(active[0].values())
    if not paid or delta != paid * PAYMENT:
        raise ValueError("stake rotation disagrees with payments")
    if run["rejection"] != "PlutusV2 evaluation failed":
        raise ValueError("missing invalid script rejection")
    return dict(
        nodes=len(ROLES),
        blocks=len(samples),
        epochs=sorted(active),
        transfers=len(txs),
        plutusV2Spends=scripts,
        stakeIncreaseLovelace=delta,
        genesisOutputs=run["genesisOutputs"],
        node=run["node"],
        signedHeaderDigest=record["headerSequenceSha256"],
        scriptHash=digest(b"\x02" + SCRIPT, 28).hex(),
        modelDigest=sha256(cbor2.dumps(data["model"])).hexdigest(),
        tip=record["tip"],
    )


def verify(folder):
    run = read(folder / "run.json")
    keys = probes(run["genesisOutputs"], read(DATA / "weights.json"))
    if read(folder / "probes.json") != {
        r: dict.fromkeys(keys, 2_000_000) for r in ROLES
    }:
        raise ValueError("dormant output probes differ across nodes")
    data = read_cbor(folder, "chain")
    pause = run["restart"]
    if not (
        0 < pause["before"] < pause["offlineTip"] < pause["after"] and pause["snapshot"]
    ):
        raise ValueError("missing script rejection or snapshot recovery")
    for role, rtt, jitter in (("relay", 90.84, 0.17), ("edge", 209.39, 2.53)):
        link = run["links"][role]
        if not link["bytes"] or (
            link["targetRttMs"],
            link["oneWayJitterMs"],
            link["mbps"],
        ) != (rtt, jitter, 100):
            raise ValueError("unused or wrong simulated link")
    return dict(
        verify_chain(run, data), disconnectedBatches=START - STOP, restart=pause
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument("--export", action="store_true")
    cli.add_argument(
        "--full-genesis",
        action="store_true",
        help="generate large genesis files without starting nodes",
    )
    args = cli.parse_args()
    if args.full_genesis:
        observations = genesis_records(args.folder, MAINNET_OUTPUTS)
        target = args.folder / "full-genesis.json"
        if args.export:
            write(target, observations)
        if read(target) != observations:
            raise ValueError("changed large genesis")
        print(json.dumps(observations, indent=2))
        raise SystemExit
    check_genesis(args.folder)
    result = verify(args.folder / "live")
    result["fork"] = verify_fork(
        args.folder / "faults", read(args.folder / "live/run.json")
    )
    path = args.folder / "summary.json"
    if args.export:
        write(path, result)
    if read(path) != result:
        raise ValueError("changed network report")
    print(json.dumps(result, indent=2))
