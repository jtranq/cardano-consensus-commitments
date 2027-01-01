"""Verify both roles and all transaction paths for the native historical comparison."""

from hashlib import sha256
from io import BytesIO
import json

import cbor2

from native_history import DATA, MAGIC, RESULT, decode, decode_block, prepare, require
from check_independent import pools, tx_cases
from election import consensus
from pair_input import trie


def audit(pairs, claims, blocks):
    results = []
    for i, (claim, raw) in enumerate(zip(claims, blocks, strict=True)):
        epoch = 639 + i
        slot, target, _ = claim
        stream = BytesIO(raw[3:])
        cbor2.load(stream)
        header, block, ids = decode_block(raw, 0, 3, stream.tell(), len(raw))
        require(slot == header[1], "wrong body")
        context = (MAGIC, slot, epoch, target)
        distributions = [decode(table) for table, _ in pairs[i:i+2]]
        roles = pools(distributions, context, trie(ids))
        state = consensus(epoch, *map(bytes.fromhex, roles["roots"]))
        paths = tx_cases(ids, context=context, state=state)
        results.append(dict(epoch=epoch, slot=slot, hash=block.hex(), pools=roles, paths=paths))
    require(len(results) == 31, "missing epoch")
    counts = {case: {k: sum(r[case][k] for r in results) for k in ("valid", "rejected")}
              for case in ("pools", "paths")}
    return dict(domain=MAGIC, signed=False, input=sha256(RESULT.read_bytes()).hexdigest(),
                counts=counts, results=results)


if __name__ == "__main__":
    pairs, claims, blocks, report = prepare()
    require(report == json.loads(RESULT.read_bytes()), "changed native comparison")
    proof_report = audit(pairs, claims, blocks)
    reference = DATA / "native-proofs.json"
    require(proof_report == json.loads(reference.read_bytes()), "historical proof mismatch")
    print(proof_report["counts"])
