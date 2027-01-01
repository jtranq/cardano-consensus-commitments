"""Cross-check the independent CIP implementation against the pinned release corpus."""

import argparse
from collections import Counter
import csv
from fractions import Fraction
import gzip
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

import cbor2

import independent_v2 as second
from election import Distribution, combine, consensus, h, word
from pair_input import trie
from review_vectors import transaction_case
from transactions import transactions
from verify_v2 import Anchor, verify_pool, verify_tx

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "results/readiness/v2"
RESULT = ROOT / "results/qualification/independent.json"


def require(condition, label):
    if not condition:
        raise ValueError(label)


def rejected(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return True
    return False


def flip(data):
    return bytes([data[0] ^ 1]) + data[1:]


def pools(rows, context, tx):
    magic, slot, epoch, root = context
    trees = [second.Tree(r) for r in rows]
    reference = [Distribution((p, a, k) for p, (a, k) in r.items()) for r in rows]
    require([t.root for t in trees] == [t.root for t in reference], "distribution roots")
    pair = second.elections(epoch, trees[0].root, trees[1].root)
    require(pair == consensus(epoch, reference[0].root, reference[1].root), "elections")
    require(root == second.commitment(magic, slot, epoch, tx, pair)
            == combine(magic, slot, epoch, tx, pair), "header root")
    anchor = Anchor(magic, slot, epoch, root.hex())
    trace = sha256()
    good = bad = 0
    for role, table in enumerate(rows):
        other = trees[1-role].root
        total = trees[role].total
        for pool in sorted(table):
            amount, key = table[pool]
            proof = trees[role].prove(pool, role)
            require(proof.hex() == reference[role].opening(pool, role), "pool proof bytes")
            trace.update(pool + proof)
            target = epoch + role

            def original(blob, money=amount, vrf=key):
                opening = dict(txRoot=tx.hex(), otherRoot=other.hex(), opening=blob.hex())
                return verify_pool(anchor, target, pool.hex(), vrf.hex(), money, total, opening)

            def independent(blob, money=amount, vrf=key):
                return second.verify(context, target, pool, vrf, money, total, tx, other, blob)

            require(original(proof) == independent(proof), "stake fraction")
            good += 1
            for args in ((flip(proof),), (proof[:-1],), (proof + bytes(32),),
                         (proof[:17] + b"\xff"*8 + proof[25:],), (proof, amount ^ 1),
                         (proof, amount, flip(key)), (proof[:-1] + flip(proof[-1:]),)):
                require(rejected(original, *args) and rejected(independent, *args),
                        "accepted malformed pool case")
                bad += 1
    return dict(roots=[t.root.hex() for t in trees], valid=good, rejected=bad,
                transcript=trace.hexdigest())


def tx_cases(ids, *, context=None, state=None):
    tx, paths = second.transactions(ids)
    require(tx == trie(ids), "transaction trie")
    vectors = transaction_case("CIP", ids, range(len(ids)))
    require((context is None) == (state is None), "incomplete transaction context")
    if context is None:
        state = h(b"independent transaction test")
        context = (20261228, 1, 0, combine(20261228, 1, 0, tx, state))
    require(context[3] == combine(*context[:3], tx, state), "wrong transaction context")
    anchor = Anchor(*context[:3], context[3].hex())

    def original(index, claim, nodes):
        return verify_tx(anchor, index, claim.hex(), dict(
            nodes=[raw.hex() for raw in nodes], elections=state.hex()))

    def independent(index, claim, nodes):
        return second.verify_tx(context, index, claim, nodes, state)

    for i, nodes in enumerate(paths):
        check = vectors["paths"][i]
        require(check["index"] == i and check["nodes"] == [n.hex() for n in nodes],
                "transaction proof bytes")
        for fn in (original, independent):
            fn(i, ids[i], nodes)
            for args in ((i, flip(ids[i]), nodes), (i, ids[i], nodes[:-1]),
                         (i, ids[i], nodes + [nodes[-1]]), (i ^ 1, ids[i], nodes),
                         (i, ids[i], [flip(nodes[0])] + nodes[1:])):
                require(rejected(fn, *args), "accepted malformed transaction case")
    return dict(root=tx.hex(), valid=len(ids), rejected=5*len(ids))


def body(block):
    stream = BytesIO(block)
    require(stream.read(3) == b"\x82\x07\x85", "expected Conway block")
    header, _ = cbor2.load(stream)
    return header, transactions(block, stream.tell())


def signed(trial):
    genesis = trial["genesis"]
    pools_by_id = genesis["extraConfig"]["stakePools"]["data"]
    tables = [{bytes.fromhex(p): (entry[field], bytes.fromhex(pools_by_id[p]["vrf"]))
               for p, entry in trial["snapshot"]["pools"].items()}
              for field in ("stakeGo", "stakeSet", "stakeMark")]
    sequence = [tables[0], *tables]
    trees = list(map(second.Tree, sequence))
    results = {}
    for block in trial["chain"]:
        b, ids = body(block)
        epoch = b[1] // genesis["epochLength"]
        roots = [trees[j].root for j in (epoch, epoch+1)]
        tx = second.transactions(ids)[0]
        context = genesis["networkMagic"], b[1], epoch, b[10]
        require(second.commitment(*context[:3], tx, second.elections(epoch, *roots)) == b[10],
                "signed root disagreement")
        if str(epoch) not in results:
            results[str(epoch)] = pools(sequence[epoch:epoch+2], context, tx)
    for label in ("missing", "incorrect"):
        b, ids = body(trial[label]["block"])
        pair = second.elections(0, trees[0].root, trees[1].root)
        expected = second.commitment(genesis["networkMagic"], b[1], 0,
                                     second.transactions(ids)[0], pair)
        require((len(b) == 10 if label == "missing" else len(b) == 11 and b[10] != expected)
                and trial[label]["adopted"] == 0, "signed negative control")
    return dict(epochs=results, signedHeaders=len(trial["chain"]), signedRejections=2)


def audit(mainnet, trial, summary, ledger=None):
    b, ids = body(mainnet["last"])
    reference = tuple({k: (n, vrf) for k, (n, vrf) in mainnet["records"][i].items()}
                      for i in (639, 640))
    stats = None
    if ledger is not None:
        derived, stats = second.derive(ledger)
        require(derived == reference, "credential-level derivation differs")
        reference = derived
    context = 764824073, b[1], 639, bytes.fromhex(summary["mainnet"]["syntheticRoot"])
    historical = pools(reference, context, trie(ids))
    corpus = [h(i.to_bytes(8, "big")) for i in range(258)]
    cases = [tx_cases(ids)] + [tx_cases(corpus[:n]) for n in (0, 1, 2, 24, 25, 256, 258)]
    return dict(historical=historical, private=signed(trial), transactionCases=cases), stats


def rehashed_controls():
    """Give malformed proofs their *own* correctly recomputed anchor."""
    key = h(b"CIP transaction")
    elections = h(b"CIP proof syntax")
    path = second.digits(24)
    leaf = cbor2.dumps([2, path, key])
    child = cbor2.dumps([2, path[1:], key])
    siblings = [None] * 16
    siblings[1] = h(child)
    branch = cbor2.dumps([0, siblings])
    siblings[2] = h(b"sibling")
    good_branch = cbor2.dumps([0, siblings])
    extension = cbor2.dumps([1, path[:1], h(child)])
    tail = cbor2.dumps([2, path[2:], key])
    inner = cbor2.dumps([1, path[1:2], h(tail)])
    cases = {
        "empty trie": [b"\x80"],
        "nonminimal array length": [b"\x98\x03" + leaf[1:]],
        "indefinite array": [b"\x9f" + leaf[1:] + b"\xff"],
        "nonminimal tag": [b"\x83\x18\x02" + leaf[2:]],
        "nonminimal byte string": [b"\x83\x02\x58\x04" + leaf[3:]],
        "trailing byte": [leaf + b"\x00"],
        "short ID": [cbor2.dumps([2, path, key[:-1]])],
        "nonnibble": [cbor2.dumps([2, b"\x10" + path[1:], key])],
        "unary branch": [branch, child],
        "short branch": [cbor2.dumps([0, siblings[:-1]]), child],
        "short sibling": [cbor2.dumps([0, siblings[:2] + [b""] + siblings[3:]]), child],
        "extension to leaf": [extension, child],
        "successive extensions": [cbor2.dumps([1, path[:1], h(inner)]), inner, tail],
        "empty extension": [cbor2.dumps([1, b"", h(good_branch)]), good_branch, child],
    }

    def trial(index, nodes, valid, label):
        root = combine(20261228, 1, 0, h(nodes[0]), elections)
        context = (20261228, 1, 0, root)
        anchor = Anchor(*context[:3], root.hex())
        proof = dict(nodes=[n.hex() for n in nodes], elections=elections.hex())
        require(rejected(verify_tx, anchor, index, key.hex(), proof) != valid
                and rejected(second.verify_tx, context, index, key, nodes, elections) != valid,
                label)

    for i in (0, 23, 24, 255, 256, 65535, 65536, 2**32 - 1, 2**32, 2**64 - 1):
        trial(i, [cbor2.dumps([2, second.digits(i), key])], True, "index encoding")
    trial(24, [good_branch, child], True, "branch")
    for label, nodes in cases.items():
        trial(24, nodes, False, label)
    for i in (-1, 2**64, True):
        trial(i, [leaf], False, "invalid index")
    return len(cases)


def pool_controls():
    """Opening syntax at u64 limits. Use synthetic sibling digests, never a huge map."""
    pool, key = h(b"pool")[:28], h(b"VRF")
    tx, other = h(b"transactions"), h(b"other distribution")
    maximum = 2**64 - 1
    counts = Counter()

    def trial(label, size, index, role, amount, total, *, valid=False,
              target=None, claimed=None, extra=b"", denominator=None, pad=False):
        # Build the putative anchor even for impossible amounts and positions.
        # A correct comparison against this digest cannot validate the syntax.
        node = h(b"\x10" + word(index) + pool + word(amount) + key)
        width, pos = size, index
        siblings = []
        while width > 1:
            if pos % 2 or pos + 1 < width or pad:
                peer = h(b"sibling" + word(width))
                siblings.append(peer)
                node = h(b"\x11" + (peer + node if pos % 2 else node + peer))
            width, pos = (width + 1) // 2, pos // 2
        meta = word(size) + word(total)
        denom = max(1, total) if denominator is None else denominator
        opened = h(b"\x12" + meta + word(denom) + node)
        pair = consensus(9, other, opened) if role else consensus(9, opened, other)
        context = 42, 1, 9, combine(42, 1, 9, tx, pair)
        anchor = Anchor(*context[:3], context[3].hex())
        blob = bytes([role]) + meta + word(index) + b"".join(siblings) + extra
        proof = dict(txRoot=tx.hex(), otherRoot=other.hex(), opening=blob.hex())
        epoch = 9 + role if target is None else target
        declared = total if claimed is None else claimed
        calls = [(verify_pool, anchor, epoch, pool.hex(), key.hex(), amount, declared, proof),
                 (second.verify, context, epoch, pool, key, amount, declared, tx, other, blob)]
        for fn, *args in calls:
            if valid:
                require(fn(*args) == Fraction(amount, max(1, total)), label)
            else:
                require(rejected(fn, *args), label)
        counts["valid" if valid else "rejected"] += 1
        return len(blob)

    for role in (0, 1):
        trial("all zero", 1, 0, role, 0, 0, valid=True)
        trial("odd carry", 2**63 + 1, 2**63, role, 1, 1, valid=True)
        length = trial("64 siblings", maximum, 0, role, maximum, maximum, valid=True)
        require(length == 2073, "maximum opening size")
        trial("last position", maximum, maximum - 1, role, 1, 2, valid=True)
        trial("empty", 0, 0, role, 0, 0)
        trial("index at count", maximum, maximum, role, 1, 2)
        trial("amount above total", 1, 0, role, 1, 0)
        trial("declared total", 1, 0, role, 1, 1, claimed=2)
        trial("wrong epoch", 1, 0, role, 1, 1, target=10 - role)
        trial("zero denominator", 1, 0, role, 0, 0, denominator=0)
        trial("padded carry", 5, 4, role, 1, 2, pad=True)
        trial("one byte over limit", maximum, 0, role, 1, 2, extra=b"\0")
    trial("unknown role", 1, 0, 2, 1, 1)
    trial("high role", 1, 0, 255, 1, 1)
    return dict(counts)


def wire_cost(headers, rows):
    sizes = Counter()
    for raw in headers:
        body, signature = cbor2.loads(raw)
        require(len(body) == 10 and cbor2.dumps([body, signature]) == raw,
                "changed original header on re-encoding")
        # A fixed-width stand-in changes the length without claiming a signature.
        extended = cbor2.dumps([body + [bytes(32)], signature])
        require(len(extended) == len(raw) + 34, "unexpected extension size")
        sizes[str(len(raw))] += 1
    return dict(epoch640=dict(headers=len(headers), originalBytes=sum(map(len, headers)),
                              originalWidths=dict(sorted(sizes.items())), extraBytes=len(headers)*34),
                projected640to669=dict(originalBlockBytes=sum(int(r["blockBytes"]) for r in rows),
                                       extraBytes=sum(int(r["blocks"]) for r in rows)*34))


def read(name):
    data = (CORPUS / (name + ".cbor.gz")).read_bytes()
    hashes = dict(reversed(line.split()) for line in (CORPUS / "SHA256SUMS").read_text().splitlines())
    require(sha256(data).hexdigest() == hashes[name + ".cbor.gz"], "archive SHA-256")
    return cbor2.loads(gzip.decompress(data))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--state", type=Path, help="exact 639 state file, also verify raw derivation")
    args = cli.parse_args()
    print("Rejected rehashed malformed transaction proofs:", rehashed_controls())
    print("Pool opening limits", pool_controls())
    recorded = json.loads(RESULT.read_text())
    mainnet = read("mainnet")
    with (CORPUS.parent / "0-on.csv").open() as f:
        require(wire_cost(mainnet["headers"], list(csv.DictReader(f))) == recorded["wire"],
                "wire cost mismatch")
    check, stats = audit(mainnet, read("network"),
                         json.loads((CORPUS / "summary.json").read_text()),
                         args.state.read_bytes() if args.state else None)
    require(check == recorded["comparisons"], "changed conformance results")
    if stats is not None:
        require(stats == recorded["derivation"] and recorded["stateSha256"] == second.STATE,
                "changed ledger-state result")
    print("Proofs, rejections and signed private roots agree.")
    print("Credential derivation checked." if stats else "Archived rows only. Supply --state for raw derivation.")
