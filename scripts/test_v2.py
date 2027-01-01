"""Membership and continuity tests independent of the node and CBOR codec."""

from dataclasses import replace
from fractions import Fraction
from hashlib import blake2b
import unittest

from election import Distribution, combine, consensus, h, pool_proof
from verify_v2 import Anchor, check_successor, issuer_weight, open_roots, verify_pool, verify_tx

TX = h(b"tx")
VRF = h(b"issuer")
COLD = h(b"pool")
POOL = blake2b(COLD, digest_size=28).digest()


def commit(epoch, active, forecast, tx=TX):
    pair = consensus(epoch, active.root, forecast.root)
    anchor = Anchor(42, epoch * 100 + 5, epoch, combine(42, epoch * 100 + 5, epoch, tx, pair).hex())
    return anchor, dict(txRoot=tx.hex(), current=active.root.hex(), next=forecast.root.hex())


class Elections(unittest.TestCase):
    def setUp(self):
        self.entries = [
            (POOL, 3, h(VRF)),
            (bytes(28), 2, h(b"key")),
            (bytes([255]) * 28, 0, h(b"idle")),
        ]
        self.next = Distribution(self.entries)
        self.active = Distribution([(POOL, 2, h(b"previous key"))])
        self.anchor, self.pair = commit(9, self.active, self.next)
        self.proof = pool_proof(TX, self.active, self.next, POOL, 1)

    def test_order_and_odd_promotion(self):
        self.assertEqual(self.next.root, Distribution(reversed(self.entries)).root)
        for n in (0, 1, 2, 3, 5, 6, 7, 8, 9, 17, 31, 32, 33):
            entries = [(i.to_bytes(28, "big"), i, h(bytes([i]))) for i in range(n)]
            tree = Distribution(entries)
            anchor, pair = commit(9, tree, tree)
            self.assertEqual(open_roots(anchor, pair).current, tree.root)
            for pool, amount, key in entries:
                for role in (0, 1):
                    path = pool_proof(TX, tree, tree, pool, role)
                    weight = verify_pool(
                        anchor, 9 + role, pool.hex(), key.hex(), amount, tree.total, path
                    )
                    self.assertEqual(weight, Fraction(amount, max(1, tree.total)))
        empty = Distribution([])
        self.assertEqual(empty.root, h(b"\x12" + bytes(23) + b"\x01"))
        with self.assertRaises(ValueError):
            empty.opening(POOL, 0)
        for role in (True, False, 1.0):
            with self.assertRaises(ValueError):
                self.active.opening(POOL, role)

    def test_issuer_bound_to_snapshot_key(self):
        self.assertEqual(
            issuer_weight(self.anchor, 10, COLD, VRF, 3, 5, self.proof), Fraction(3, 5)
        )
        for keys in [(COLD, h(VRF)), (h(COLD), VRF), (COLD, b""), (b"", VRF)]:
            with self.assertRaises(ValueError):
                issuer_weight(self.anchor, 10, *keys, 3, 5, self.proof)
        rotated = Distribution([(POOL, 3, h(b"new key")), *self.entries[1:]])
        self.assertNotEqual(rotated.root, self.next.root)

    def test_current_opening_cannot_bootstrap_its_own_epoch(self):
        anchor, _ = commit(10, self.next, self.next)
        current = pool_proof(TX, self.next, self.next, POOL, 0)
        verify_pool(anchor, 10, POOL.hex(), h(VRF).hex(), 3, 5, current)
        with self.assertRaises(ValueError):
            issuer_weight(anchor, 10, COLD, VRF, 3, 5, current)

    def test_proof_and_claim_mutations(self):
        valid = [self.anchor, 10, POOL.hex(), h(VRF).hex(), 3, 5, self.proof]
        for name in ("network", "slot", "epoch", "root"):
            value = TX.hex() if name == "root" else getattr(self.anchor, name) + 1
            with self.assertRaises(ValueError):
                verify_pool(replace(self.anchor, **{name: value}), *valid[1:])
        for i, value in [
            (1, 9),
            (1, 11),
            (1, True),
            (2, "00" * 28),
            (3, TX.hex()),
            (4, 2),
            (4, True),
            (5, 4),
            (5, 2**64),
        ]:
            with self.assertRaises(ValueError):
                verify_pool(*valid[:i], value, *valid[i + 1 :])
        raw = bytes.fromhex(self.proof["opening"])
        paths = [raw[:-1], raw + b"\0", raw + TX, b""]
        for i in range(len(raw)):
            paths.append(raw[:i] + bytes([raw[i] ^ 1]) + raw[i + 1 :])
        mutations = [dict(opening=p.hex()) for p in paths]
        mutations.extend(
            [
                dict(otherRoot=TX.hex()),
                dict(txRoot=VRF.hex()),
                dict(extra=0),
                dict(opening="gg" * 28),
            ]
        )
        for change in mutations:
            with self.assertRaises(ValueError):
                verify_pool(*valid[:-1], self.proof | change)

    def test_continuity(self):
        after, pair = commit(10, self.next, self.active)
        self.assertEqual(
            check_successor(self.anchor, self.pair, after, pair).current, self.next.root
        )
        for second in [
            commit(11, self.next, self.active),
            commit(10, self.active, self.next),
            (after, pair | dict(next=TX.hex())),
        ]:
            with self.assertRaises(ValueError):
                check_successor(self.anchor, self.pair, *second)

    def test_transaction(self):
        leaf = b"\x83\x02\x42\0\0\x58\x20" + TX
        anchor, _ = commit(9, self.active, self.next, h(leaf))
        proof = dict(
            nodes=[leaf.hex()], elections=consensus(9, self.active.root, self.next.root).hex()
        )
        verify_tx(anchor, 0, TX.hex(), proof)
        for index, tx, p in [
            (1, TX, proof),
            (0, VRF, proof),
            (0, TX, proof | dict(elections=TX.hex())),
        ]:
            with self.assertRaises(ValueError):
                verify_tx(anchor, index, tx.hex(), p)

    def test_bad_distribution(self):
        for entries in [
            self.entries * 2,
            [(POOL, -1, VRF)],
            [(POOL, True, VRF)],
            [(POOL, 0, b"")],
            [(b"", 0, VRF)],
            [(POOL, 2**64 - 1, VRF), self.entries[1]],
        ]:
            with self.assertRaises(ValueError):
                Distribution(entries)
