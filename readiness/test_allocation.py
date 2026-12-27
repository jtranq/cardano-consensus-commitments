"""Protect the comparison against mismatched inputs and unbalanced runs."""

from collections import Counter
from itertools import pairwise, permutations
import unittest
from unittest.mock import patch

from allocation import ARMS, orders
from allocation_mainnet import SAMPLE, check_traces, report
from allocation_report import check, groups, metric, summarize, totals


class Allocation(unittest.TestCase):
    def test_position_and_predecessor_balance(self):
        for i in range(24):
            passes = list(orders(i))
            for column in zip(*passes, strict=True):
                self.assertCountEqual(column, ARMS)
            self.assertEqual(
                Counter(pair for row in passes for pair in pairwise(row)),
                Counter(permutations(ARMS, 2)),
            )

    def test_control_and_counters(self):
        record = dict(
            build="primed",
            mode="off",
            passIndex=0,
            schedule="abc",
            startedNs=20,
            elapsedNs=30,
            marks=[[5], [27]],
            before=[10, 11],
            after=[11, 13],
            peakRssBytes=200,
            allocatedBytes=500,
            residencyBytes=20,
        )
        args = (0, ARMS[0]), {"off": "abc"}, 10
        self.assertEqual(check(record, *args), (50, [1, 2]))
        for key, bad in dict(
            build="lean",
            mode="on",
            schedule="xyz",
            passIndex=1,
            startedNs=8,
            elapsedNs=25,
            after=[9, 12],
        ).items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                check({**record, key: bad}, *args)

    def test_subtract_within_build_before_grouping(self):
        passes = [
            {
                arm: [dict(threadBytes=n, slot=1, kind="sibling")]
                for arm, n in zip(ARMS, (200, 200 + x, 500, 500 + y), strict=True)
            }
            for x, y in [(40, 10), (45, 15), (50, 10), (500, 10)]
        ]
        self.assertEqual(list(groups(passes, [1], None)), [("one", [47.5, 10])])
        self.assertEqual(list(groups(passes, None, {1})), [("preparing", [47.5, 10])])
        self.assertEqual(list(groups(passes, None, set())), [("ready", [47.5, 10])])
        self.assertEqual(summarize([(10, 8), (20, 22)])["regressions"], 1)
        with self.assertRaises(ValueError):
            summarize([(0, 1)])

    def test_overlap_and_swap_are_separate(self):
        record = dict(before=[1, 1], after=[1, 1], allocatedBytes=50, peakRssBytes=100)
        points = [dict(wholeNs=100, gcNs=0, slot=1, threadBytes=100)]
        control = metric(record, points)
        slow = metric(
            {**record, "allocatedBytes": 70, "after": [1, 2]},
            [dict(wholeNs=1000100, gcNs=1000000, slot=2, threadBytes=115)],
        )
        runs = [{(b, m): control if m == "off" else slow for b, m in ARMS}]
        summary = totals(runs)["runtime"]["lean"]
        self.assertEqual(summary["miss1ms"], 1)
        self.assertEqual(summary["missesWith1msMoreGc"], 1)
        self.assertEqual(summary["pairsWithoutSystemSwap"], 0)
        self.assertEqual(summary["worstPair"]["on"]["p99Slot"], 2)

    def test_reordered_block_sizes(self):
        a = SAMPLE.pack(1, 1, 2, 3, 4)
        b = SAMPLE.pack(2, 3, 4, 5, 6)

        def trial(lean, raw):
            return dict(
                builds=dict(primed="a", lean=lean),
                epochs=[dict(inputSha256="x", samples=raw)],
            )

        with patch(
            "allocation_mainnet.read_cbor",
            side_effect=[trial("b", a + b), trial("c", b + a)],
        ):
            with self.assertRaisesRegex(ValueError, "different mainnet input"):
                check_traces("first", "second")

    def test_match_the_published_epoch(self):
        expected = dict(epoch=640, sequenceSha256="ab" * 32, stakeRoot="cd" * 32)
        row = dict(
            **expected,
            stakeBytes=[80, 60],
            inputSha256="ab" * 32,
            samples=SAMPLE.pack(1, 10, 30, 12, 20),
        )
        retained = dict(builds=dict(primed="a", lean="b"), epochs=[row])
        with (
            patch(
                "allocation_mainnet.reference",
                return_value=[dict(**expected, blocks=1, transactions=1)],
            ),
            patch("allocation_mainnet.read_cbor", return_value=retained),
        ):
            result = report(None)
            self.assertEqual(
                result["totalBytes"], dict(primed=120, lean=92, savedPct=100 * 28 / 120)
            )
            self.assertEqual(result["blocksWithHigherTxAllocation"], 1)
            for key, bad in dict(
                samples=SAMPLE.pack(2, 10, 30, 12, 20),
                stakeRoot="ff" * 32,
                sequenceSha256="ee" * 32,
                stakeBytes=[0, 1],
            ).items():
                retained["epochs"] = [{**row, key: bad}]
                with self.subTest(key=key), self.assertRaises(ValueError):
                    report(None)
