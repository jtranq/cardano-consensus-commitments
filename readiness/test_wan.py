"""Tests for the equal-height sync protocol and per-node event joins."""

import gzip
from pathlib import Path
import tempfile
import unittest

import cbor2
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from wan_report import check_payments, duration, timing, epoch_forges, rehearsal
from wan_sync import compare_sync, h, matched_prefix, ORDER, prefix


class DistributedPilot(unittest.TestCase):
    def setUp(self):
        self.traces = {
            name: dict(
                blocks=[dict(hash=name, epoch=0, txids=["payment"])],
                stakeRoots=["weights"],
            )
            for name in ORDER
        }

    def test_trim_empty_tail_only(self):
        self.traces["0-on"]["blocks"].append(dict(txids=[]))
        self.assertEqual(matched_prefix(self.traces)["count"], 1)
        self.traces["0-on"]["blocks"][1]["txids"].append("late")
        with self.assertRaisesRegex(ValueError, "transfers"):
            matched_prefix(self.traces)

    def test_mismatched_workload(self):
        self.traces["1-on"]["blocks"][0]["txids"] = ["another"]
        with self.assertRaisesRegex(ValueError, "transfers"):
            matched_prefix(self.traces)

    def test_require_complete_sync(self):
        schedule = matched_prefix(self.traces)
        samples = [
            dict(
                trial=n,
                repeat=i,
                tip=n,
                stake="weights",
                blocks=1,
                bytes=10,
                elapsedUs=101 if n.endswith("-on") else 100,
                resource=dict(peakRss=30),
            )
            for i in range(2)
            for n in (ORDER if i == 0 else ORDER[::-1])
        ]
        self.assertEqual(compare_sync(schedule, samples, 2)["percent"][0]["medianUs"], 1)
        with self.assertRaises(ValueError):
            compare_sync(schedule, samples[:-1], 2)
        for key in ("tip", "stake", "blocks", "repeat"):
            bad = dict(samples[0])
            bad[key] = None
            with self.assertRaisesRegex(ValueError, "sync sample"):
                compare_sync(schedule, [bad, *samples[1:]], 2)

    def test_check_payment_id_and_signature(self):
        key = Ed25519PrivateKey.generate()
        public = key.public_key().public_bytes_raw()
        body = {2: 123}
        txid = h(cbor2.dumps(body))
        wrong_signature = key.sign(b"wrong")
        encoded = cbor2.dumps([body, {0: [[public, wrong_signature]]}, True, None])
        payments = cbor2.dumps([[encoded]])
        with self.assertRaisesRegex(ValueError, "wrong payment ID"):
            check_payments(payments, [["wrong"]])
        with self.assertRaises(InvalidSignature):
            check_payments(payments, [[txid.hex()]])

    def test_first_local_forge_uses_slot_order(self):
        trace = dict(
            slots={"b": 8, "a": 3, "c": 10, "d": 14},
            forged={"a": 70, "b": 84, "c": 110, "d": 144},
            snapshots={"8": 80, "10": 101, "14": 140},
        )
        result = epoch_forges(trace, 10)
        self.assertEqual(
            result["first"], [dict(slot=3, elapsedUs=None), dict(slot=10, elapsedUs=9)]
        )
        self.assertEqual(result["later"]["observed"], 2)
        self.assertEqual(result["later"]["p99Us"], 4)
        del trace["slots"]["a"]
        with self.assertRaisesRegex(ValueError, "incomplete"):
            epoch_forges(trace, 10)

    def test_rehearsal_is_separate(self):
        sites = {
            s: dict(
                mode="on",
                count=48,
                chain=["x", s],
                tip=dict(hash=s),
                blocks=[dict(txids=[])],
            )
            for s in "abc"
        }
        self.assertEqual(rehearsal(sites, [])["commonBlocks"], 1)
        self.assertFalse(rehearsal(sites, [])["agreed"])
        sites["c"]["tip"]["hash"] = "wrong"
        with self.assertRaisesRegex(ValueError, "tip"):
            rehearsal(sites, [])

    def test_missing_intervals(self):
        trace = dict(push={"a": 1, "b": 2}, valid={"b": 7})
        result = timing([duration(trace, k) for k in "ab"])
        self.assertEqual(result["missing"], 1)
        self.assertEqual(result["p99Us"], 5)
        with self.assertRaises(ValueError):
            timing([None, -1])

    def test_prefix_excludes_losing_branch(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            src = root / "chain"
            (src / "immutable").mkdir(parents=True)
            (src / "volatile").mkdir()
            (src / "protocolMagicId").write_text("123")

            def block(key):
                return b"\x82\x07\x85" + cbor2.dumps(key) + b"\x80\x80\xa0\x80"

            (src / "immutable/00000.chunk").write_bytes(block(1))
            (src / "volatile/blocks-0.dat").write_bytes(block(2) + block(3))
            dst = root / "restored"
            prefix(src, dst, [h(cbor2.dumps(n)).hex() for n in (1, 3)])
            self.assertEqual((dst / "volatile/blocks-0.dat").read_bytes(), block(1) + block(3))
            with self.assertRaisesRegex(ValueError, "missing prefix"):
                prefix(src, root / "other", ["not-present"])


class LongWan(unittest.TestCase):
    def setUp(self):
        from wan_long import sync_order

        self.rows = [
            dict(
                trial=trial,
                role=role,
                mode=mode,
                before=dict(utc=f"2026-01-01T00:{i:02d}:00+00:00"),
                after=dict(utc=f"2026-01-01T00:{i:02d}:01+00:00"),
                elapsedUs=900000,
            )
            for i, (trial, role, mode) in enumerate(sync_order())
        ]

    def test_order(self):
        from wan_long_report import check_cold_order

        self.assertEqual(len(self.rows), 36)
        check_cold_order(self.rows)
        for rows in (self.rows[:-1], self.rows[::-1], self.rows * 2):
            with self.assertRaises(ValueError):
                check_cold_order(rows)

    def test_clock(self):
        from wan_long_report import check_cold_order

        self.rows[1]["before"] = self.rows[0]["after"]
        with self.assertRaisesRegex(ValueError, "overlapping"):
            check_cold_order(self.rows)
        self.rows[0]["elapsedUs"] = 1000001
        with self.assertRaisesRegex(ValueError, "lifetime"):
            check_cold_order(self.rows)

    def test_build(self):
        from wan_long_report import check_build

        source = dict(nodeSha256="abc", cliSha256="def")
        check_build(source, source)
        for key in source:
            with self.assertRaisesRegex(ValueError, "inconsistent"):
                check_build(source, {**source, key: "other"})

    def test_signed_empty_body(self):
        from long_sync_report import payment_block
        from wan_long_report import check_bodies

        _, (size, digest) = payment_block([])
        block = dict(txids=[], header=cbor2.dumps([[0] * 6 + [size, digest], b"x"]).hex())
        check_bodies([block], [])
        with self.assertRaisesRegex(ValueError, "unused"):
            check_bodies([block], [b"extra"])
        block["header"] = cbor2.dumps([[0] * 6 + [size + 1, digest], b"x"]).hex()
        with self.assertRaisesRegex(ValueError, "body"):
            check_bodies([block], [])

    def test_timeout_kept_separate_from_retry(self):
        from wan_long_report import check_attempts

        row = self.rows[0]
        trial = dict(index=0, trial=0, role=row["role"], mode=row["mode"])
        failure = dict(
            **trial,
            launchUtc=row["before"]["utc"],
            outcome="timeout",
            timeoutSeconds=240,
        )
        success = dict(
            **trial,
            launchUtc=self.rows[5]["before"]["utc"],
            outcome="complete",
            elapsedUs=row["elapsedUs"],
        )
        self.assertEqual(check_attempts([failure, success], [row])[row["role"]], [0])
        error = dict(**trial, launchUtc=self.rows[2]["before"]["utc"], outcome="error", exitCode=1)
        self.assertEqual(
            check_attempts([failure, error, success], [row])[row["role"]], [0, 0]
        )
        for attempts in (
            [dict(error, exitCode=0), success],
            [dict(error, elapsedUs=12), success],
            [failure],
            [success, failure],
            [dict(failure, elapsedUs=77), success],
            [failure, dict(success, mode="on")],
        ):
            with self.assertRaises(ValueError):
                check_attempts(attempts, [row])

    def test_divergent_control_is_never_an_accepted_trial(self):
        from wan_long_report import divergent_control, load, read
        from wan_report import check_headers

        folder = Path(__file__).resolve().parents[1] / "results/readiness/wan-long"
        raw = load(folder / "1-off-divergent.json.gz")
        weights = read(folder.parent / "weights.json")
        ids = load(folder / "ids.json.gz")
        with self.assertRaisesRegex(ValueError, "inconsistent sites"):
            check_headers(raw["sites"], weights, ids)
        raw["ends"]["a"]["txids"] = ["unverified"]
        raw["ends"]["b"]["txids"] = ["unverified"]
        with gzip.open(folder / "payments.cbor.gz") as f:
            payments = [tx for batch in cbor2.load(f) for tx in batch]
        with self.assertRaisesRegex(ValueError, "empty block"):
            divergent_control(raw, weights, ids, payments)
