"""Guard the allocation comparisons and the offline block transport model."""

from collections import Counter
from itertools import groupby
import unittest

import cbor2

from encoding import check_builds, check_linux, compare, design, NETWORK, roots_order
from long_sync_report import payment_block
from measure import h
from sync_diagnostics import contrast, gaps, pack, PREFIX, restore, route


class EncoderTest(unittest.TestCase):
    def test_cached_builds_are_not_a_comparison(self):
        builds = dict(old="a", new="b", oldRoot="c", newRoot="d")
        check_builds(dict(builds=builds))
        for change in (dict(new="a"), dict(newRoot="c")):
            with self.assertRaises(ValueError):
                check_builds(dict(builds=builds | change))

    def test_linux_placement_and_throttling(self):
        start = dict(
            cpus=[0, 1],
            cores=["0,8", "1,9"],
            swapKiB=0,
            swapLimit="0",
            swapBytes="0",
            swapIn=0,
            swapOut=0,
            throttled=2,
            throttledUs=100,
            cpuLimit="max 100000",
            memoryLimit="max",
        )
        check_linux(start, start.copy())
        for change in (
            dict(cores=["0,8", "0,8"]),
            dict(throttled=3),
            dict(swapKiB=100, swapLimit="max"),
            dict(throttledUs=101),
        ):
            with self.assertRaises(ValueError):
                check_linux(start, start | change)

    def test_balanced_replays(self):
        rows = [
            [name for i, name in group]
            for _, group in groupby(design(), lambda item: item[0])
        ]
        self.assertEqual(len(rows), 10)
        for row in rows:
            self.assertEqual(set(row), set(NETWORK))
        for column in zip(*rows, strict=True):
            self.assertEqual(Counter(column), {k: 2 for k in NETWORK})
        self.assertEqual(
            list(roots_order())[:4], [(0, "old"), (0, "new"), (1, "new"), (1, "old")]
        )

    def test_pair_before_taking_median(self):
        runs = [
            dict(on=dict(n=x), off=dict(n=y))
            for x, y in [(200, 100), (300, 400), (1000, 800)]
        ]
        sample = compare(runs, "on", "off")["n"]
        self.assertEqual(sample["paired"], [100, -100, 200])
        self.assertEqual(sample["delta"]["median"], 100)
        self.assertEqual(sample["percent"]["median"], 25)


class TransportTest(unittest.TestCase):
    def setUp(self):
        _, info = payment_block([])
        fields = [1, 41, b"x"] + [None] * 3 + list(info) + [None] * 2
        self.signed = cbor2.dumps([fields, b"fixture"])
        self.point = h(self.signed)
        self.cache = {self.point: self.signed}
        self.raw = PREFIX + self.signed + b"\x80\x80\xa0\x80"
        self.frame = pack(self.raw)

    def test_lossless_and_cache_miss(self):
        self.assertEqual(restore(self.frame, self.point, self.cache), self.raw)
        self.assertIsNone(restore(self.frame, self.point, {}))
        self.assertEqual(len(self.frame), len(self.raw) - len(self.signed) + 34)

    def test_reject_different_point_header_or_body(self):
        with self.assertRaisesRegex(ValueError, "requested header"):
            restore(self.frame, b"o" * 32, self.cache)
        with self.assertRaisesRegex(ValueError, "cached header"):
            restore(self.frame, self.point, {self.point: self.signed + b"x"})
        for frame in (self.frame + b"x", self.frame[:-1] + b"\xa0"):
            with self.assertRaisesRegex(ValueError, "block body"):
                restore(frame, self.point, self.cache)
        with self.assertRaisesRegex(ValueError, "envelope"):
            pack(self.frame[1:])

    def test_two_controls_and_strict_limit(self):
        self.assertTrue(contrast(100, 100, 101)["aboveBoth"])
        self.assertTrue(contrast(100, 105, 100)["belowBoth"])
        mismatch = contrast(100, 102, 101)
        self.assertFalse(mismatch["aboveBoth"] or mismatch["belowBoth"])
        self.assertEqual(mismatch["meanControl"], 0)

    def test_both_peers_get_transport_savings(self):
        def sample(size):
            return dict(bytes=size, elapsedUs=100, mbps=100, gaps={})

        stats = route(
            [dict(off=sample(1000), repeat=sample(1000), on=sample(1068))],
            dict(off=100, on=134),
        )
        self.assertAlmostEqual(stats["trafficPct"]["median"], 6.8)
        self.assertAlmostEqual(stats["modeledPct"]["median"], 100 * 34 / 900)
        self.assertAlmostEqual(stats["serializationUs"]["median"], 5.44)

    def test_gaps_include_startup_but_reject_missing_events(self):
        self.assertEqual(
            gaps([100000, 100020, 400020]),
            {"50": 400000, "100": 400000, "250": 300000, "1000": 0},
        )
        for rows in ([1, None, 3], [2, 1], []):
            with self.assertRaises(ValueError):
                gaps(rows)
