"""Regression checks for long-chain relay comparisons."""

from collections import Counter
from itertools import pairwise, permutations
import unittest
from unittest.mock import patch

from relay_calibration import LENGTHS, MS
from relay_comparison import ARMS, ORDERS, comparisons, process
from relay_pair import inspect
from relay_replay import BUILD


def sample(latency, rss):
    return dict(
        p99Ns={str(n): latency for n in LENGTHS},
        fullP99Ns=latency,
        peakRssBytes=rss,
    )


class RelayComparison(unittest.TestCase):
    def test_balance(self):
        self.assertEqual(len(set(ORDERS)), 8)
        self.assertEqual(len(ARMS), 32)
        for column in zip(*ORDERS, strict=True):
            self.assertEqual(Counter(column), {arm: 2 for arm in BUILD})
        transitions = Counter(pair for order in ORDERS for pair in pairwise(order))
        self.assertEqual(transitions, {p: 2 for p in permutations(BUILD, 2)})

    def test_signed_effects_and_absolute_control(self):
        group = dict(
            upstream=sample(3 * MS, 100),
            repeat=sample(2 * MS, 98),
            disabled=sample(4 * MS, 101),
            enabled=sample(4 * MS, 102),
        )
        result = comparisons([group] * 8)
        primary = result["comparisons"]["enabledVsUpstream"]
        self.assertEqual(primary["latencyNs"]["misses"], 8)
        self.assertEqual(primary["latencyNs"]["rank"], 7)
        self.assertEqual(primary["peakRssPct"]["misses"], 8)
        self.assertEqual(
            result["comparisons"]["enabledVsDisabled"]["latencyNs"]["median"], 0
        )
        signed = result["comparisons"]["repeatVsUpstream"]
        self.assertEqual(signed["latencyNs"]["misses"], 0)
        self.assertEqual(signed["peakRssPct"]["median"], -2)
        controls = result["repeatability"]
        self.assertFalse(controls["withinBounds"])
        self.assertEqual(controls["latencyNs"]["10000"]["misses"], 8)
        self.assertAlmostEqual(controls["peakRssPct"]["upper"], 200 / 98)
        with self.assertRaisesRegex(ValueError, "incomplete comparison"):
            comparisons([group] * 7)

    def test_arm_and_executable_are_bound_to_the_signed_chain(self):
        trial = dict(
            binaries=dict(stock="s", candidate="c"),
            schedules=dict(off="old", on="new"),
        )
        i = ARMS.index("enabled")
        record = dict(label="disabled")
        with self.assertRaisesRegex(ValueError, "arm order"):
            process(record, i, trial)
        record.update(label="enabled", before={}, after={}, elapsedNs=1, index=i)
        for exe, key in [("s", "new"), ("c", "old")]:
            record.update(executable=exe, schedule=key)
            with self.assertRaisesRegex(ValueError, "invalid process"):
                process(record, i, trial)

    @patch("relay_pair.BLOCKS", 1)
    @patch("relay_pair.verify_configs", return_value=b"root")
    @patch("relay_pair.payments", return_value=("digest", [(0, [])]))
    @patch("relay_pair.read_cbor")
    def test_reject_replaced_archive_and_wrong_header_size(self, read, *_):
        pair = dict(source="wrong", headers={"off": [b"a"], "on": [b"b"]}, files={})
        read.return_value = pair
        with self.assertRaisesRegex(ValueError, "wrong payment archive"):
            inspect(None)
        pair["source"] = "digest"
        with self.assertRaisesRegex(ValueError, "header overhead"):
            inspect(None)
