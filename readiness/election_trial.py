"""Run or recheck two v2 epoch transitions and signed invalid-header controls."""

import argparse
from dataclasses import asdict
from fractions import Fraction
import gzip
from hashlib import blake2b
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import cbor2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "devnet"))
from cluster import (
    PAYMENT,
    configure,
    events,
    generate,
    node,
    ports,
    prepare_payments,
    query,
    read,
    submit,
    wait_for,
    write,
)
from measure import block_records, h, trie
from scenarios import find_event
from election import Distribution, combine, consensus, pool_proof
from review_vectors import transaction_case
from verify_v2 import Anchor, check_successor, issuer_weight, verify_tx
from sites_report import initial_weights

MAGIC = 20261228
K = 15
LENGTH = K * 20
GENESIS = {era + "GenesisFile": era.lower() + "-genesis.json"
           for era in ("Byron", "Shelley", "Alonzo", "Conway", "Dijkstra")}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def ordered(root, name):
    return sorted(block_records(root / name / "db"), key=lambda r: r[1][0])


def live(binary, cli, seed, root):
    ((payment, tx_id),) = prepare_payments(cli, seed, 1)
    configure(seed, root, MAGIC, k=K, slot=0.08)
    p, r = ports(2)

    def reached(log, slot):
        tip = query(cli, log, MAGIC, "tip")
        return tip if (tip.get("slot") or 0) >= slot else None

    with node(binary, seed, root, "producer", p, [r], 1, ipc=True) as producer:
        with node(binary, seed, root, "relay", r, [p], ipc=True) as relay:
            wait_for(lambda: reached(producer, 1), 40, "first block")
            submit(cli, producer, MAGIC, payment)
            before = wait_for(lambda: reached(relay, LENGTH + 60), 70, "changed forecast")
            wait_for(lambda: find_event(relay, "TookSnapshot"), 20, "ledger snapshot")
        with node(binary, seed, root, "relay", r, [p], ipc=True) as relay:
            wait_for(lambda: find_event(relay, "ReplayFromSnapshot"), 25, "snapshot restore")
            after = wait_for(lambda: reached(relay, 2 * LENGTH + 12), 75, "forecast promotion")
            snapshot = query(cli, relay, MAGIC, "stake-snapshot", "--all-stake-pools")
    require(not find_event(relay, "InvalidBlock"), "relay rejected a valid block")
    size = after["block"] + 1
    chain = ordered(root, "relay")[:size]
    source = ordered(root, "producer")[:size]
    require(
        len(chain) == size and [x[0] for x in chain] == [x[0] for x in source], "relay divergence"
    )
    return dict(
        genesis=read(root / "shelley-genesis.json"),
        chain=[bytes(row[4]) for row in chain],
        payment=tx_id,
        restart=before["hash"],
        restored=True,
        snapshot=snapshot,
        tip=after["hash"],
    )


def negative(binary, peer, cli, seed, root):
    configure(seed, root, MAGIC, k=K, slot=0.08)
    p, r = ports(2)
    with node(binary, seed, root, "validator", r, [p], ipc=True) as validator, node(
        peer, seed, root, "producer", p, [r], 1, ipc=True
    ) as producer:
        rejection = wait_for(
            lambda: find_event(validator, "InvalidBlock"), 45, "signed invalid block"
        )
        wait_for(
            lambda: (query(cli, producer, MAGIC, "tip").get("block") or 0) >= 2,
            30,
            "invalid branch extension",
        )
        tip = query(cli, validator, MAGIC, "tip")
        require(
            not tip.get("hash")
            and tip.get("block") is None
            and not any(
                e["data"].get("kind") == "ValidCandidate"
                and e["data"]["block"] != "genesis (origin)"
                for e in events(validator)
            ),
            "incompatible chain adopted",
        )
    first = ordered(root, "producer")[0]
    return dict(
        block=bytes(first[4]),
        hash=rejection["block"]["hash"],
        error=str(rejection["error"]),
        adopted=0,
        inputs={name: (root / name).read_bytes() for name in ("config.json", *GENESIS.values())
                if (root / name).is_file()},
    )


def replay_negative(rejection, oracle):
    """Run on the retained public genesis files and the exact rejected block."""
    files = rejection["inputs"]
    cfg = json.loads(files["config.json"])
    paths = {k: v for k, v in cfg.items() if k.endswith("GenesisFile")}
    require("ShelleyGenesisFile" in paths and all(k in GENESIS and GENESIS[k] == v for k, v in paths.items())
            and set(files) == {"config.json", *paths.values()}, "wrong replay inputs")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, data in files.items():
            (root / name).write_bytes(data)
        chain = root / "rejected.cbor"
        chain.write_bytes(cbor2.dumps([rejection["block"]]))
        result = subprocess.run([oracle, "--reject", root / "config.json", chain],
                                check=True, timeout=90, text=True, stdout=subprocess.PIPE)
    return [line for line in result.stdout.splitlines() if " InvalidCommitment " in line]


def run(build, cli, stock):
    from v2_replay import PRIVATE_FILES, private

    with TemporaryDirectory(dir="/tmp") as tmp:
        work = Path(tmp)
        seed = work / "seed"
        generate(cli, seed, pools=3, magic=MAGIC)
        binary = build / "honest"
        # Both fixtures use the 2,400-slot epoch expected by the translation probes.
        paths = []
        for era, major in (("Conway", 8), ("Dijkstra", 10)):
            root = work / era
            configure(seed, root, MAGIC, k=120, major=major)
            path = root / "config.json"
            config = read(path)
            config["Test" + era + "HardForkAtEpoch"] = 1
            write(path, config)
            paths.append(path)
        subprocess.run([build / "check-lifecycle", "--activation", *paths], check=True, timeout=90)
        trial = live(binary, cli, seed, work / "accepted")
        replay = work / "transfer"
        private(build / "v2-analyser", work / "accepted", replay, trial["chain"], MAGIC, LENGTH,
                node="relay")
        trial["transfer"] = {name: (replay / name).read_bytes() for name in PRIVATE_FILES}
        chain = work / "chain.cbor"
        chain.write_bytes(cbor2.dumps(trial["chain"]))
        subprocess.run(
            [build / "check-lifecycle", "--elections", work / "accepted/config.json", chain],
            check=True,
            timeout=180,
        )
        for label, peer in (("missing", stock), ("incorrect", build / "incompatible")):
            trial[label] = negative(binary, peer, cli, seed, work / label)
            trial[label]["reapplication"] = replay_negative(trial[label], build / "check-lifecycle")
            print("Signed rejection replay", label, trial[label]["reapplication"], flush=True)
        return trial


def decode_block(raw, missing=False):
    from archive import decode

    stream = BytesIO(raw)
    stream.seek(3)
    header, signature = cbor2.load(stream)
    require(
        len(signature) == 448 and cbor2.dumps([header, signature]) == raw[3 : stream.tell()],
        "noncanonical private header",
    )
    if not missing:
        require(
            stream.tell() - 3 == 34 + len(cbor2.dumps([header[:10], signature])),
            "wrong extension length",
        )
    return decode(raw, 0, 3, stream.tell() - 3, len(raw), fields=10 if missing else 11)


def distributions(genesis, chain, trial):
    extra = genesis["extraConfig"]
    weights = initial_weights(genesis)

    def tree(weights):
        return Distribution(
            (p, n, bytes.fromhex(extra["stakePools"]["data"][p.hex()]["vrf"]))
            for p, n in weights.items()
        )

    initial = tree(weights)
    payments = [(i, b, ids) for i, (b, _, ids) in enumerate(chain) if ids]
    require(len(payments) == 1, "expected one payment")
    i, b, ids = payments[0]
    require(b[1] < LENGTH and ids == [bytes.fromhex(trial["payment"])], "wrong payment block")
    _, bodies, _, _, invalid = cbor2.loads(trial["chain"][i])[1]
    (payment,) = bodies
    source, delegated = payment[1]
    address, amount = delegated
    require(
        not invalid
        and set(payment) == {0, 1, 2}
        and len(payment[0]) == 1
        and len(source[0]) == 29
        and len(address) == 57
        and address[0] == 0
        and amount == PAYMENT,
        "not a simple transfer to a delegator",
    )
    receiver = genesis["extraConfig"]["stakeCredentials"]["data"][address[-28:].hex()]
    weights[bytes.fromhex(receiver)] += amount
    changed = tree(weights)
    require(changed.root != initial.root, "unchanged stake")
    # Rewards affect the new mark at epoch two. Compare the first two sets
    # independently and use the restored relay's ledger for the third forecast.
    snapshot = trial["snapshot"]

    def snapshot_tree(field):
        amounts = {bytes.fromhex(k): v[field] for k, v in snapshot["pools"].items()}
        require(
            amounts.keys() == weights.keys() and sum(amounts.values()) == snapshot["total"][field],
            "wrong snapshot pools",
        )
        return tree(amounts)

    require(
        initial.root == snapshot_tree("stakeGo").root
        and changed.root == snapshot_tree("stakeSet").root,
        "snapshot rotation disagrees with payment",
    )
    return initial, changed, snapshot_tree("stakeMark")


def check_network(trial):
    genesis = trial["genesis"]
    require(genesis["networkMagic"] == MAGIC and genesis["epochLength"] == LENGTH, "wrong network")
    chain = list(map(decode_block, trial["chain"]))
    initial, changed, mark = distributions(genesis, chain, trial)
    epochs = [(initial, initial), (initial, changed), (changed, mark)]
    parent = None
    slot = -1
    restarted = False
    boundaries = []
    examples = {}
    previous = {}
    for height, (body, key, ids) in enumerate(chain):
        require(body[0] == height and body[1] > slot and body[2] == parent, "nonconsecutive blocks")
        slot = body[1]
        parent = key
        epoch = slot // LENGTH
        active, future = epochs[epoch]
        tx = trie(ids)
        pair = consensus(epoch, active.root, future.root)
        require(
            body[10] == combine(MAGIC, slot, epoch, tx, pair),
            "Haskell and Python roots differ at height " + str(height),
        )
        anchor = Anchor(MAGIC, slot, epoch, body[10].hex())
        opening = dict(txRoot=tx.hex(), current=active.root.hex(), next=future.root.hex())
        if key.hex() == trial["restart"]:
            require(epoch == 1 and trial["restored"], "restart missed the forecast")
            restarted = True
        if ids:
            path = transaction_case("private", ids, [0])["paths"][0]["nodes"]
            examples["transaction"] = dict(nodes=path, elections=pair.hex())
            verify_tx(anchor, 0, trial["payment"], examples["transaction"])
            examples["tx-claim"] = dict(anchor=asdict(anchor), index=0, txId=trial["payment"])
        if epoch and epoch not in previous:
            before, roots, prior = previous[epoch - 1]
            check_successor(before, roots, anchor, opening)
            # Construct the issuer proof using only the preceding block's distribution.
            pool = blake2b(body[3], digest_size=28).digest()
            forecast = prior[1]
            amount, vrf = forecast.entries[pool]
            proof = pool_proof(bytes.fromhex(roots["txRoot"]), *prior, pool, 1)
            weight = issuer_weight(before, epoch, body[3], body[4], amount, forecast.total, proof)
            require(weight == Fraction(amount, forecast.total) > 0, "incorrect issuer weight")
            boundaries.append(
                dict(
                    anchorSlot=before.slot,
                    firstSlot=slot,
                    epoch=epoch,
                    root=active.root.hex(),
                    weight=str(weight),
                )
            )
            if epoch == 2:
                examples["pool"] = proof
                examples["pool-claim"] = dict(
                    anchor=asdict(before),
                    targetEpoch=epoch,
                    poolId=pool.hex(),
                    vrfHash=vrf.hex(),
                    amount=amount,
                    total=forecast.total,
                )
                examples["roots"] = roots
        # Choose an earlier anchor so the last, unsettled block of an epoch
        # need not be available. This does not itself establish settlement.
        previous.setdefault(epoch, (anchor, opening, (active, future)))
    require(
        restarted and parent.hex() == trial["tip"] and len(boundaries) == 2,
        "incomplete transition trial",
    )
    rejected = {}
    for label in ("missing", "incorrect"):
        rejection = trial[label]
        missing = label == "missing"
        body, key, ids = decode_block(rejection["block"], missing)
        require(
            not ids
            and body[0] == 0
            and body[1] < LENGTH
            and body[2] is None
            and key.hex() == rejection["hash"],
            "wrong negative fixture",
        )

        def expected(forecast):
            return combine(MAGIC, body[1], 0, trie([]), consensus(0, initial.root, forecast))

        reason = rejection["error"]
        require(
            "InvalidCommitment" in reason
            and expected(initial.root).hex() in reason
            and ("Nothing" in reason) == missing
            and rejection["adopted"] == 0,
            "wrong rejection reason",
        )
        if not missing:
            require(
                body[10] == expected(h(initial.root)) and body[10].hex() in reason,
                "wrong forecast control",
            )
        if "reapplication" in rejection:
            values = expected(initial.root).hex(), "missing" if missing else body[10].hex()
            require(rejection["reapplication"] == [
                " ".join((state, "InvalidCommitment", *values)) for state in ("initial", "restored")
            ], "inconsistent rejection on reapplication")
        rejected[label] = key.hex()
    return (
        dict(
            blocks=len(chain),
            restart=trial["restart"],
            tip=trial["tip"],
            transitions=boundaries,
            rejected=rejected,
        ),
        examples,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--run", nargs=3, type=Path, metavar=("BUILD", "CLI", "STOCK"))
    parser.add_argument(
        "--publish",
        action="store_true",
        help="write the summary and examples to a fresh output folder",
    )
    args = parser.parse_args()
    folder = args.folder
    archive = folder / "network.cbor.gz"
    if args.run:
        from v2_suite import retain, tools

        local = tuple(p.resolve() for p in args.run)
        before = tools(*local)
        trial = run(*local)
        report, proofs = check_network(trial)
        from check_independent import signed
        from praos_replay import network

        print(signed(trial))

        oracle = args.run[0].resolve() / "check-lifecycle"
        print(network(trial, oracle))
        subprocess.run(
            [sys.executable, ROOT / "scripts/praos_replay.py", "--oracle", oracle], check=True
        )
        folder.mkdir(parents=True, exist_ok=True)
        with archive.open("xb") as f:
            f.write(gzip.compress(cbor2.dumps(trial), mtime=0))
        print(report, flush=True)
        from election_fork import exercise
        from v2_network import exercise as relay_exercise

        try:
            exercise(args.run[0].resolve(), args.run[1].resolve(), folder / "fork")
            relay_exercise(*local[:2], folder / "relays")
            retain(folder, before, *local)
        except Exception as error:
            import os

            if os.environ.get("GITHUB_ACTIONS") == "true":
                message = str(error).replace("%", "%25").replace("\n", "%0A").replace("\r", "%0D")
                print("::error title=Private v2 fork, replay and relays::" + message, flush=True)
            raise
    else:
        from election_snapshot import verify

        report, proofs = check_network(cbor2.loads(gzip.decompress(archive.read_bytes())))
        outputs = {**proofs, "summary": dict(network=report, mainnet=verify(folder))}
        for name, record in outputs.items():
            path = folder / (name + ".json")
            if args.publish:
                require(not path.exists(), "output exists")
                write(path, record)
            else:
                require(read(path) == record, "changed " + name)
        print(outputs["summary"])
        if not args.publish and folder.resolve() == (ROOT / "results/readiness/v2").resolve():
            subprocess.run([sys.executable, ROOT / "scripts/check_independent.py"], check=True)
            subprocess.run([sys.executable, ROOT / "scripts/audit_handoffs.py"], check=True)
