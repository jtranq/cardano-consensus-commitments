"""Checks for the upstream vs upstream repeatability experiment."""

from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from integrated import DATA
from long_sync import read_cbor
from relay_calibration import (
    BLOCKS,
    LENGTHS,
    MEASURED,
    MS,
    PAIRS,
    WARMUP,
    check_plan,
    compare,
    differences,
    summarize,
    timings,
)
from relay_fixture import traffic


def process(latency, rss):
    return dict(
        p99Ns={str(n): latency for n in LENGTHS},
        fullP99Ns=latency,
        peakRssBytes=rss,
    )


class Calibration(unittest.TestCase):
    def test_repeat_kept_the_binary_and_workload(self):
        first = DATA / "qualification/calibration-first"
        second = DATA / "qualification/calibration"
        original = json.loads((first / "trial.json").read_bytes())
        repeated = json.loads((second / "trial.json").read_bytes())
        self.assertEqual(repeated.pop("rssSource"), "gnu-time")
        self.assertEqual(original, repeated)
        for name in ("plans.cbor.gz", "chain.cbor.gz"):
            self.assertTrue((first / name).read_bytes() == (second / name).read_bytes())
        initial = json.loads((first / "summary.json").read_bytes())["results"]
        rerun = json.loads((second / "summary.json").read_bytes())["results"]
        self.assertIsNone(initial["comparisons"]["peakRssPct"])
        self.assertIsNone(initial["comparisons"]["withinBounds"])
        self.assertEqual(len({r["outerWait4Bytes"] for r in rerun["processes"]}), 1)
        self.assertGreater(len({r["peakRssBytes"] for r in rerun["processes"]}), 1)
        self.assertTrue(
            all(r["peakRssBytes"] < r["outerWait4Bytes"] for r in rerun["processes"])
        )

    def test_payment_demand(self):
        rows = traffic()
        self.assertEqual(len(rows), BLOCKS)
        self.assertEqual(rows[8192:], rows[: BLOCKS - 8192])
        self.assertEqual(sum(int(r["transactions"]) for r in rows[WARMUP:]), 88208)

    def test_nearest_rank_and_warmup(self):
        rows = [
            dict(
                wholeNs=10**9 if i < WARMUP else i - WARMUP + 1,
                gcNs=0,
                slot=i,
                threadBytes=1,
            )
            for i in range(BLOCKS)
        ]
        rows[-1]["gcNs"] = 5
        data = timings(rows)
        self.assertEqual(
            data["p99Ns"], {"130": 129, "1000": 990, "5000": 4950, "10000": 9900}
        )
        self.assertEqual(data["p99Slot"], WARMUP + 9899)
        self.assertEqual(data["top100WithGc"], 1)
        self.assertEqual(data["validationGcNs"], 5)
        self.assertEqual(data["fullP99Ns"], 10**9)
        self.assertEqual(data["threadBytes"], MEASURED)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            timings(rows[:-1])

    def test_absolute_bound_keeps_both_directions(self):
        x = differences([MS, -MS] * 4, MS)
        self.assertEqual(x["signedMedian"], 0)
        self.assertEqual(x["absoluteMedian"], MS)
        self.assertEqual(x["misses"], 8)
        self.assertEqual((x["rank"], x["coverage"]), (7, 247 / 256))
        x = differences([-MS * 5, -MS, 0, 1, 2, 3, 4, 5], MS)
        self.assertEqual(x["upper"], MS)
        self.assertEqual(x["maximumAbsolute"], 5 * MS)

    def test_either_limit_is_strict(self):
        a = process(MS, 100)
        b = process(2 * MS, 100)
        c = process(MS, 102)
        for pair in ([a, b], [b, a], [a, c], [c, a]):
            self.assertFalse(compare(pair * PAIRS)["withinBounds"])
        good = [process(2 * MS - 1, 101), a] * PAIRS
        self.assertTrue(compare(good)["withinBounds"])
        with self.assertRaisesRegex(ValueError, "incomplete"):
            compare(good[:-1])

    def test_unknown_peak_cannot_pass(self):
        incomplete = [process(MS, None) for _ in range(PAIRS * 2)]
        comparison = compare(incomplete)
        self.assertIsNone(comparison["peakRssPct"])
        self.assertIsNone(comparison["withinBounds"])
        incomplete[0]["peakRssBytes"] = 128
        with self.assertRaisesRegex(ValueError, "missing child RSS"):
            compare(incomplete)

    def test_upstream_plan_only(self):
        plans = read_cbor(DATA / "qualification/relay", "plans")
        check_plan(plans["stock"])
        with self.assertRaisesRegex(ValueError, "upstream"):
            check_plan(plans["candidate"])

    @patch("relay_calibration.BLOCKS", 130)
    @patch("relay_calibration.WARMUP", 0)
    @patch("relay_calibration.MEASURED", 130)
    def test_reject_mismatched_or_partial_trace(self):
        raw = next(
            r
            for r in read_cbor(DATA / "qualification/relay", "0-enabled")
            if r["label"] == "upstream"
        )
        raw.update(
            index=0, executable="original", involuntarySwitches=3, voluntarySwitches=5
        )
        # The older layout used sparse slots. Preserve every timing and
        # map the six events for each extension onto its consecutive slot.
        for i, event in enumerate(raw["marks"]):
            event[2] = i // 6
        key = raw["schedule"]

        def check(r):
            return summarize(r, 0, "original", key)

        self.assertGreater(check(raw)["threadBytes"], 0)
        self.assertIsNone(check(raw)["peakRssBytes"])
        for change in ({}, {"childPeakKiB": 0}, {"childPeakKiB": raw["peakRssBytes"]}):
            with self.assertRaises(ValueError):
                summarize({**raw, **change}, 0, "original", key, child_rss=True)
        child = {**raw, "childPeakKiB": 110000}
        stats = summarize(child, 0, "original", key, child_rss=True)
        self.assertEqual(stats["peakRssBytes"], 110000 * 1024)
        self.assertEqual(stats["outerWait4Bytes"], raw["peakRssBytes"])
        with self.assertRaises(ValueError):
            check(child)
        for change in (
            dict(executable="different"),
            dict(schedule="other"),
            dict(index=1),
            dict(marks=raw["marks"][:-1]),
            dict(involuntarySwitches=-1),
        ):
            with self.subTest(field=next(iter(change))), self.assertRaises(ValueError):
                check({**raw, **change})
        altered = deepcopy(raw)
        altered["marks"][0][2] += 1
        with self.assertRaisesRegex(ValueError, "unexpected trace"):
            check(altered)
