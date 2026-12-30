"""Generate interleaved Plutus V2 spends and payments in one dependency chain."""

import csv
from pathlib import Path

import cbor2
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from workload import PAYMENT, Payment, digest, padding, read

# aiken uplc encode --cbor --hex readiness/sum.uplc (Aiken v1.1.21).
SCRIPT = bytes.fromhex(
    "5836010000222325333573466e1ccc004005208004375a0062930b112999ab9a3370e00290000a4000266e00004cc008008cdc0800a40041"
)
ADDRESS = b"\x70" + digest(b"\x02" + SCRIPT, 28)
ANSWER = sum(range(257))
BUDGET = [1_000_000, 650_000_000]
COLLATERAL = 10_000_000
FEE = 1_000_000
TRAFFIC = Path(__file__).resolve().parents[1] / "results/readiness/traffic.csv"


def integrity(answer, model):
    redeemers = {(0, 0): [answer, BUDGET]}
    # Inline datums stay in the spent output. There is no datum witness.
    return digest(cbor2.dumps(redeemers) + cbor2.dumps({1: model})), redeemers


def spend(private, prev, collateral, outputs, model, width, answer=ANSWER):
    body = {0: cbor2.CBORTag(258, [[prev, 0]]), 1: outputs, 2: FEE}
    witness = {}
    if collateral is not None:
        body[11], witness[5] = integrity(answer, model)
        body[13] = cbor2.CBORTag(258, [[collateral, 2]])
        witness[6] = cbor2.CBORTag(258, [SCRIPT])
    aux = padding(width - len(cbor2.dumps([body, witness, True, None])) - 105)
    if aux is not None:
        body[7] = digest(cbor2.dumps(aux))
    txid = digest(cbor2.dumps(body))
    public = private.public_key().public_bytes_raw()
    witness[0] = cbor2.CBORTag(258, [[public, private.sign(txid)]])
    raw = cbor2.dumps([body, witness, True, aux])
    if len(raw) > 16384:
        raise ValueError("oversized workload transaction")
    return Payment(raw, txid)


def scripted(seed, details, model, count):
    source, recipient, balance = details
    key = read(seed / "utxo-keys/utxo1/utxo.skey")
    private = Ed25519PrivateKey.from_private_bytes(
        cbor2.loads(bytes.fromhex(key["cborHex"]))
    )
    source = bytes.fromhex(source)
    if digest(private.public_key().public_bytes_raw(), 28) != source[1:]:
        raise ValueError("unexpected genesis signer")
    prev = digest(source)
    collateral = bad = None
    batches = []
    index = 0
    with TRAFFIC.open() as stream:
        demand = list(csv.DictReader(stream))[:count]
    if count < 1 or len(demand) != count:
        raise ValueError("unavailable traffic sample")
    for row in demand:
        n = int(row["transactions"])
        batch = []
        for j in range(n):
            balance -= FEE + (PAYMENT if j == 0 else 0)
            if index == 0:
                balance -= COLLATERAL
            if balance < COLLATERAL:
                raise ValueError("insufficient funds")
            change = {0: source, 1: balance}
            if index % 4 == 0:
                change.update({0: ADDRESS, 2: [1, cbor2.CBORTag(24, b"\x00")]})
            outputs = [change]
            if j == 0:
                outputs.append({0: bytes.fromhex(recipient), 1: PAYMENT})
            if index == 0:
                outputs.append({0: source, 1: COLLATERAL})
            ref = collateral if index % 4 == 1 else None
            args = private, prev, ref, outputs, model, int(row["bodyBytes"]) // n
            if index == 1:
                bad = spend(*args, answer=0)
            payment = spend(*args)
            prev = payment.txid
            if index == 0:
                collateral = prev
            batch.append(payment)
            index += 1
        batches.append(batch)
    if bad is None:
        raise ValueError("no script invocation")
    return batches, bad
