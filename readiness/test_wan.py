"""Tests for the equal-height sync protocol and per-node event joins."""

from pathlib import Path
import tempfile
import unittest

import cbor2

from wan_report import duration, timing
from wan_sync import compare_sync, h, matched_prefix, ORDER, prefix


class DistributedPilot(unittest.TestCase):
    def setUp(self):
        self.traces = {
            name: dict(blocks=[dict(hash=name, epoch=0, txids=["payment"])], stakeRoots=["weights"])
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
