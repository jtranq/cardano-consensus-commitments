"""Compare a reconstructed v2 forecast with a complete historical epoch of issuer keys."""

import argparse
import csv
from fractions import Fraction
import gzip
from hashlib import blake2b, file_digest
import json
from pathlib import Path

import cbor2

from archive import INDEX, decode, first_chunk
from election import Distribution, combine, consensus, pool_proof
from pair_input import MAGIC, h, trie
from replay_mainnet import INITIAL, START
from stake import snapshot
from vectors import rows, u64
from verify_v2 import Anchor, issuer_weight, verify_pool

OUTPUT = Path(__file__).resolve().parents[1] / "results/readiness"
STATE = "2f21c4722e88d2f6f22e4003e885c5fb653c93304b514f74213dced5474c6a59"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def extract(db):
    state = db / f"ledger/{START}/state"
    with state.open("rb") as source:
        digest = file_digest(source, "sha256").hexdigest()
    require(digest == STATE, "expected the final epoch 639 checkpoint")
    records = snapshot(state, 639, with_vrf=True)
    headers = []
    for chunk in range(first_chunk(640) - 1, first_chunk(641)):
        data = db / "immutable" / f"{chunk:05}"
        blocks = data.with_suffix(".chunk").read_bytes()
        entries = list(INDEX.iter_unpack(data.with_suffix(".secondary").read_bytes()))
        if chunk == first_chunk(640) - 1:
            last = blocks[entries[-1][0] :]
            continue
        for offset, skip, length, _, key, _ in entries:
            raw = blocks[offset + skip : offset + skip + length]
            require(h(raw) == key, "immutable index mismatch")
            headers.append(raw)
    return dict(stateSha256=digest, records=records, last=last, headers=headers)


def check(data):
    require(data["stateSha256"] == STATE, "wrong source snapshot")
    with (OUTPUT / "0-on.csv").open() as stream:
        reference = next(csv.DictReader(stream))
    last = data["last"]
    previous, tip, ids = decode(last, 0, 3, len(cbor2.dumps(cbor2.loads(last[3:]))), len(last))
    require(tip.hex() == INITIAL and previous[1] == START, "wrong predecessor")
    current, forecast = [
        Distribution((k, amount, vrf) for k, (amount, vrf) in data["records"][e].items())
        for e in (639, 640)
    ]
    v1 = rows(4, [p + u64(forecast.entries[p][0]) for p in forecast.index], forecast.total)
    require(
        reference["epoch"] == "640" and v1.hex() == reference["stakeRoot"],
        "replayed stake mismatch",
    )
    tx = trie(ids)
    root = combine(MAGIC, START, 639, tx, consensus(639, current.root, forecast.root))
    anchor = Anchor(MAGIC, START, 639, root.hex())
    stats = {}
    for role, tree in enumerate((current, forecast)):
        sizes = []
        for pool, (amount, vrf) in tree.entries.items():
            proof = pool_proof(tx, current, forecast, pool, role)
            weight = verify_pool(
                anchor, 639 + role, pool.hex(), vrf.hex(), amount, tree.total, proof
            )
            require(weight == Fraction(amount, tree.total), "incorrect weight")
            sizes.append(len(bytes.fromhex(proof["opening"])) + 64)
        stats[str(639 + role)] = dict(
            pools=len(sizes),
            lovelace=tree.total,
            root=tree.root.hex(),
            zeroBalances=sum(n == 0 for n, _ in tree.entries.values()),
            minProofBytes=min(sizes),
            maxProofBytes=max(sizes),
        )
    issuers = set()
    headers = data["headers"]
    require(len(headers) == int(reference["blocks"]), "incomplete epoch")
    for raw in headers:
        body, signature = cbor2.loads(raw)
        require(
            len(body) == 10
            and signature
            and body[0] == previous[0] + 1
            and body[2] == tip
            and body[1] > previous[1],
            "broken header chain",
        )
        pool = blake2b(body[3], digest_size=28).digest()
        proof = pool_proof(tx, current, forecast, pool, 1)
        amount, _ = forecast.entries[pool]
        weight = issuer_weight(anchor, 640, body[3], body[4], amount, forecast.total, proof)
        require(weight > 0, "zero weight issuer")
        issuers.add(pool)
        previous, tip = body, h(raw)
    require(
        cbor2.loads(headers[0])[0][1] == int(reference["firstSlot"])
        and previous[1] == int(reference["lastSlot"])
        and tip.hex() == reference["tip"],
        "incorrect epoch endpoints",
    )
    common = current.entries.keys() & forecast.entries.keys()
    return dict(
        sourceStateSha256=STATE,
        slot=START,
        predecessor=INITIAL,
        syntheticRoot=root.hex(),
        distributions=stats,
        changedVrfHashes=sum(current.entries[k][1] != forecast.entries[k][1] for k in common),
        comparedStakeRootV1=v1.hex(),
        headers=len(headers),
        issuers=len(issuers),
        tip=tip.hex(),
    )


def verify(folder):
    return check(cbor2.loads(gzip.decompress((folder / "mainnet.cbor.gz").read_bytes())))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument(
        "--db", type=Path, help="extract from the trusted local immutable and ledger directories"
    )
    args = cli.parse_args()
    if args.db:
        data = extract(args.db)
        check(data)
        args.folder.mkdir(parents=True, exist_ok=True)
        with (args.folder / "mainnet.cbor.gz").open("xb") as output:
            output.write(gzip.compress(cbor2.dumps(data, canonical=True), mtime=0))
    print(json.dumps(verify(args.folder), indent=2))
