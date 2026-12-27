"""Checks for matched block layouts and forging counter attribution."""

from collections import Counter
import itertools
import unittest

from forge_replay import ARMS, CASES, design, trace
from forge_report import check_run, contrast, live_diagnostic, paging, validate_timing


class ForgeTest(unittest.TestCase):
    def test_every_layout_gets_all_nine_combinations(self):
        rows = list(design())
        self.assertEqual(len(rows), 162)
        groups = {}
        for layout, case, arm in rows:
            groups.setdefault(layout, {}).setdefault(case, []).append(arm)
        self.assertEqual(len(groups), 18)
        for case in CASES:
            self.assertEqual(
                Counter(tuple(row[case]) for row in groups.values()),
                Counter({x: 3 for x in itertools.permutations(ARMS)}),
            )
        self.assertEqual(
            Counter(tuple(row) for row in groups.values()),
            Counter({x: 3 for x in itertools.permutations(CASES)}),
        )

    def test_trace_cannot_shift_to_a_different_height(self):
        sample = [dict(height=0, forgeNs=90)]
        self.assertEqual(trace("forge-stats,0,10,1,0,3", sample), [[90, 10, 1, 0, 3]])
        for text in (
            "",
            "forge-stats,1,10,1,0,3",
            "forge-stats,0,10,1,0,3\nforge-stats,1,10,1,0,3",
        ):
            with self.assertRaises(ValueError):
                trace(text, sample)

    def test_system_paging_does_not_exclude_a_run(self):
        self.assertTrue(paging(dict(before=[0, 0], after=[1, 0])))
        self.assertFalse(paging(dict(before=[1, 2], after=[1, 2])))
        with self.assertRaises(ValueError):
            paging(dict(before=[1, 1], after=[0, 1]))

    def test_bad_collection_or_allocation_counters(self):
        for fields in (
            [1, 2, 1, 2, 1],
            [1, 2, 0, 0, 1],
            [1, 0, 0, 0, 0],
            [1, 2**64 - 5, 0, 0, 0],
            [0, 1, 1, 1, 1],
            [1, 2, 0, 0],
        ):
            with self.assertRaises(ValueError):
                validate_timing(fields)

    def test_prefix_excludes_exactly_one_additional_block(self):
        values = [[v * 1_000_000, 1, 0, 0, 0] for v in (100, 50, 30, 20, *([1] * 127))]
        row = dict(
            case="prefix",
            arm="enabled",
            timings=values,
            commitments=[b"x"] * 131,
            bodies="hash",
        )
        result = check_run(row, "hash", row["commitments"])
        self.assertEqual(result["firstMs"], 50)
        self.assertEqual(result["p99Ms"], 30)
        self.assertEqual(result["afterFirstP99Ms"], 20)
        for change in (
            dict(case="cold"),
            dict(bodies="other"),
            dict(commitments=[]),
            dict(arm="disabled"),
        ):
            with self.assertRaises(ValueError):
                check_run(row | change, "hash", row["commitments"])

    def test_layout_pairing_and_strict_limit(self):
        rows = [
            dict(enabled=dict(p99Ms=a), upstream=dict(p99Ms=b), disabled=dict(p99Ms=b))
            for a, b in [(2, 1), (3, 9), (10, 7)]
        ]
        d = contrast(rows)["enabledVsUpstream"]["p99Ms"]
        self.assertEqual([d["median"], d["misses"]], [1, 2])

    def test_startup_sensitivity_does_not_replace_primary(self):
        observed = live_diagnostic()
        self.assertEqual(observed["firstSlowest"]["enabled"], 6)
        pairs = observed["comparisons"]["enabledVsUpstream"]
        self.assertEqual(pairs["p99Ms"]["misses"], 3)
        self.assertEqual(pairs["p99Ms"]["median"], 1.063)
        self.assertEqual(pairs["afterFirstP99Ms"]["median"], 0.1665)
