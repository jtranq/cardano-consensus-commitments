"""Verify the public signed block examples without an Actions archive or a running node."""

import argparse
from hashlib import blake2b
from pathlib import Path

import cbor2

from v2_activation import (ERAS, FAULTS, MAGIC, combine, consensus,
                           decode, h, pools, read, require, trie, tx_cases)
from election import Distribution


def stake_pair(header, amounts):
    # Exactly one registered pool on each branch of this fixture.
    require(isinstance(amounts, list) and len(amounts) == 2
            and all(type(n) is int and 0 < n < 2**64 for n in amounts), "bad weights")
    pool = blake2b(header[3], digest_size=28).digest()
    key = h(header[4])
    rows = [{pool: (n, key)} for n in amounts]
    pair = [Distribution([(pool, n, key)]).root for n in amounts]
    return rows, pair


def check(report, samples):
    signed = report["signed"]
    expected = ["first" + str(i) for i in range(4)] + ["lastLegacy", "payment", "successor"]
    if signed:
        expected.extend(FAULTS)
    require([s["case"] for s in samples] == expected, "missing or reordered examples")
    positive = report["positive"]
    epochs = positive["epochs"]
    require([v["era"] for v in epochs] == list(ERAS), "wrong transitions")
    blocks = 0
    issuer = None
    chain = []
    for e, (sample, first) in enumerate(zip(samples[:4], epochs, strict=True)):
        b, key, ids = decode(bytes.fromhex(sample["block"]), e, signed and e > 0)
        if issuer is None:
            issuer = b[3:5]
        require(not ids and b[3:5] == issuer and b[0] == blocks == first["height"]
                and b[1] == first["slot"] and key.hex() == first["hash"]
                and b[9] == first["version"] and len(b) == first["fields"]
                and first["blocks"] > 0, "different first block")
        blocks += first["blocks"]
        chain.append(b)
        if e == 0:
            require(b[2] is None and sample["stake"] is None, "wrong origin")
            continue
        rows, pair = stake_pair(b, sample["stake"])
        require([x.hex() for x in pair] == positive["roots"][e-1:e+1], "wrong election roots")
        tx = trie(ids)
        root = combine(MAGIC, b[1], e, tx, consensus(e, *pair))
        require(not signed or root == b[10], "different commitment")
        require(first["proofs"] == pools(rows, (MAGIC, b[1], e, root), tx), "proof disagreement")
    require(blocks == positive["blocks"], "wrong chain length")
    last, key, ids = decode(bytes.fromhex(samples[4]["block"]), 0, False)
    require(not ids and last[3:5] == issuer and last[0] + 1 == chain[1][0]
            and last[1] < chain[1][1] and key == chain[1][2], "disconnected boundary")
    for e, field in enumerate(("paymentHeight", "successorHeight"), start=1):
        raw = bytes.fromhex(samples[4+e]["block"])
        payment, _, ids = decode(raw, e, signed)
        require(len(ids) == 1 and payment[3:5] == issuer and payment[0] == positive[field]
                and ids[0].hex() == positive["payments"][e-1]
                and chain[e][0] < payment[0] < chain[e+1][0], "different payment")
        if e == 2:
            tx = cbor2.loads(raw)[1][1][0][0][0]
            require(set(tx[0]) == {(bytes.fromhex(positive["payments"][0]), 0)},
                    "disconnected payment")
        state = consensus(e, *stake_pair(payment, samples[e]["stake"])[1])
        context = MAGIC, payment[1], e, combine(MAGIC, payment[1], e, trie(ids), state)
        require(not signed or payment[10] == context[3], "payment anchor")
        tx_cases(ids, context=context, state=state)
    for sample, case in zip(samples[7:], report["controls"], strict=True):
        fault = sample["case"]
        epoch = 0 if fault == "early" else 1
        b, key, ids = decode(bytes.fromhex(sample["block"]), epoch, fault != "missing")
        require(not ids and case["fault"] == fault and key.hex() == case["rejected"]
                and b[1] == case["slot"] and b[0] == case["accepted"]
                and (b[0] == 0) == (epoch == 0), "different rejected block")
        current, forecast = stake_pair(b, sample["stake"])[1]

        def root(future):
            return combine(MAGIC, b[1], epoch, trie(ids), consensus(epoch, current, future))

        expected_root = root(forecast) if epoch else None
        supplied = b[10] if len(b) == 11 else None
        require(supplied != expected_root and case["expected"] ==
                (expected_root.hex() if expected_root else None) and case["supplied"] ==
                (supplied.hex() if supplied else None), "wrong commitment comparison")
        if supplied:
            require(supplied == root(h(forecast) if fault == "incorrect" else forecast),
                    "unexpected fault")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    record = read(parser.parse_args().record)
    require(record["activation"]["signed"] is True, "expected signed candidate")
    check(record["activation"], record["vectors"])
    print("Verified ten signed examples, the activation link, pool and payment proofs and all three faults.")
