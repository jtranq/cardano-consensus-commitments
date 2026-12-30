"""Negative checks for the independent post-run audit."""

import json
from pathlib import Path
import tempfile
import unittest

import cbor2

from boundary import verify
from cluster import CONTROL, MAGIC, PAYMENT, read
from measure import block_records, check, combine, distribution, h, summary, trie


def snapshot(total):
    return {"total": {"stakeSet": total}, "pools": {"ab" * 28: {"stakeSet": total}}}


class AuditTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for role in ("producer", "relay", "edge"):
            (self.root / role).mkdir()
        (self.root / "edge/db/volatile").mkdir(parents=True)
        self.snapshots = {0: snapshot(8), 1: snapshot(8), 2: snapshot(8 + 2 * PAYMENT)}
        self.payments = [(None, h(cbor2.dumps({0: i})).hex()) for i in range(2)]

    def make_chain(self, magic=MAGIC, wrong=False):
        def event(role, us, kind, **data):
            row = {"at": f"2026-01-01T00:00:00.{us:06d}Z", "data": dict(kind=kind, **data)}
            with (self.root / role / "events.jsonl").open("a") as log:
                log.write(json.dumps(row) + "\n")

        parent = None
        with (self.root / "edge/db/volatile/blocks-0.dat").open("wb") as disk:
            for epoch in range(3):
                slot = 100 * epoch + 1
                bodies = [{0: 0}, {0: 1}] if epoch == 0 else []
                ids = [h(cbor2.dumps(b)) for b in bodies]
                body = [epoch, slot, parent] + [0] * 7
                if magic == MAGIC:
                    weights = distribution(self.snapshots[epoch])
                    body.append(combine(magic, slot, epoch, trie(ids), weights))
                if wrong:
                    bodies.reverse()
                header = [body, b"test"]
                disk.write(cbor2.dumps([7, [header, bodies, [], {}, []]]))
                parent = h(cbor2.dumps(header))
                key = parent.hex()
                event("producer", 0, "TraceForgingMempoolSnapshot", slot=slot)
                event("producer", 2, "TraceForgedBlock", block=key)
                event("producer", 3, "TraceAdoptedBlock", blockHash=key)
                event("relay", 5, "ValidCandidate", block=f"{key}@{slot}")
                event("edge", 9, "ValidCandidate", block=f"{key}@{slot}")

    def audit(self, magic=MAGIC):
        return check(self.root, 1, magic, self.snapshots, self.payments, 240)

    def test_preserve_raw_candidate_blocks_for_replay(self):
        self.make_chain()
        db = self.root / "edge/db"
        original = (db / "volatile/blocks-0.dat").read_bytes()
        raw = [bytes(block[-1]) for block in block_records(db)]
        self.assertEqual(len(raw), 3)
        self.assertEqual(b"".join(raw), original)
        self.assertEqual([cbor2.loads(b)[1][0][0][0] for b in raw], [0, 1, 2])

    def test_chain_and_trace(self):
        self.make_chain()
        result = summary(self.audit())["enabled"]
        self.assertEqual(result["all"]["blocks"], 3)
        self.assertEqual(result["nonempty"]["transactions"], 2)
        self.assertEqual(result["all"]["forgeUs"]["median"], 2)
        self.assertEqual(result["all"]["edgeUs"]["p95"], 7)
        with self.assertRaisesRegex(ValueError, "control contains"):
            self.audit(CONTROL)

    def test_missing(self):
        self.make_chain(CONTROL)
        self.assertEqual(len(self.audit(CONTROL)), 3)
        with self.assertRaisesRegex(ValueError, "commitment mismatch"):
            self.audit()

    def test_reordered_bodies(self):
        self.make_chain(wrong=True)
        with self.assertRaisesRegex(ValueError, "commitment mismatch at 1"):
            self.audit()

    def test_matching_root_but_wrong_payment_balance(self):
        self.snapshots[2] = snapshot(9)
        self.make_chain()
        with self.assertRaisesRegex(ValueError, "active stake change"):
            self.audit()

    def test_wrong_snapshot(self):
        self.make_chain()
        self.snapshots[2] = snapshot(9)
        with self.assertRaisesRegex(ValueError, "commitment mismatch at 201"):
            self.audit()
        self.snapshots[2]["total"]["stakeSet"] = 10
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.audit()

    def test_missing_peer_trace(self):
        self.make_chain()
        (self.root / "edge/events.jsonl").write_text("")
        with self.assertRaises(KeyError):
            self.audit()


class BoundaryTests(unittest.TestCase):
    def setUp(self):
        self.pair = read(Path(__file__).resolve().parents[1] / "results/devnet/boundary.json")
        self.anchor = "e2287ba5bdcdb28f8c849ac046dba9b026dc89ed4d99565439f9cbadfc2a3ae9"

    def test_published_headers(self):
        self.assertEqual([slot for slot, _ in verify(self.pair, self.anchor)], [199, 201])
        with self.assertRaisesRegex(ValueError, "wrong header hash"):
            verify(self.pair, "00" * 32)

    def test_replaced_distribution(self):
        self.pair[1]["snapshot"] = self.pair[0]["snapshot"]
        with self.assertRaisesRegex(ValueError, "incorrect commitment"):
            verify(self.pair, self.anchor)

    def test_reversed_ids(self):
        self.pair[0]["transactions"].reverse()
        with self.assertRaisesRegex(ValueError, "incorrect commitment"):
            verify(self.pair, self.anchor)

    def test_disconnected_header(self):
        raw = bytearray.fromhex(self.pair[0]["header"])
        raw[-1] ^= 1
        self.pair[0]["header"] = raw.hex()
        with self.assertRaisesRegex(ValueError, "broken parent link"):
            verify(self.pair, self.anchor)
