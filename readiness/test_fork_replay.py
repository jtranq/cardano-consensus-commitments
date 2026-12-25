"""Detect changed arrivals, mismatched timing boundaries and invalid evidence."""

from collections import Counter
from itertools import groupby
import unittest

import cbor2

from fork_compare import allocation_groups, candidates
from fork_runner import design, check_environment
from fork_schedule import COUNT, STEP, header, plan
from long_sync_report import payment_block


class Replay(unittest.TestCase):
    def test_deliveries(self):
        deliveries = list(plan())
        self.assertEqual(len(deliveries), 1156)
        self.assertEqual(len({s for s, _, _ in deliveries}), 1156)
        self.assertEqual(
            Counter(k for _, _, k in deliveries),
            dict(extend=766, waiting=130, sibling=130, switch=130),
        )
        self.assertIn((41999, 41999, "sibling"), deliveries)
        self.assertIn((42000, 42042, "switch"), deliveries)
        selected = []
        for slot, tip, kind in deliveries:
            if kind == "switch":
                self.assertEqual(selected[-1], slot - 1)
                selected[-1:] = [slot, slot + STEP]
            elif kind != "waiting":
                selected.append(slot)
            self.assertEqual(selected[-1], tip)
        self.assertEqual(selected, list(range(0, STEP * COUNT, STEP)))

    def test_balanced_runs(self):
        rounds = [
            tuple(label.split("-")[1] for label, _ in group)
            for _, group in groupby(design(), lambda v: v[0].split("-")[0])
        ]
        self.assertEqual(len(set(rounds)), 6)
        for position in zip(*rounds, strict=True):
            self.assertEqual(Counter(position), dict(on=2, off=2, repeat=2))

    def test_paired_sibling_allocations(self):
        preparation = {f"{i}-on": {41: "prepare.partial"} for i in range(6)}
        samples = {}
        for i in range(6):
            samples[f"{i}-off"] = {0: 100, 41: 50, 83: 30}
            samples[f"{i}-on"] = {0: 200, 41: 80 + i, 83: 31}
            samples[f"{i}-repeat"] = samples[f"{i}-off"].copy()
        result = allocation_groups(preparation, samples)
        self.assertEqual(result["cold"]["on"]["median"], 100)
        self.assertEqual(result["siblingWithPreparation"]["on"]["median"], 32.5)
        self.assertEqual(result["siblingWithoutPreparation"]["on"]["median"], 1)
        self.assertEqual(result["siblingWithPreparation"]["repeat"]["median"], 0)
        del samples["3-repeat"][41]
        with self.assertRaisesRegex(ValueError, "allocation samples"):
            allocation_groups(preparation, samples)
        preparation["5-on"].clear()
        with self.assertRaisesRegex(ValueError, "preparation schedules"):
            allocation_groups(preparation, samples)

    def test_swap_and_affinity(self):
        base = dict(
            swapKiB=1024,
            swapLimit="0",
            swapBytes="0",
            cpus=[1, 2],
            cores=["1,13", "2,14"],
        )
        check_environment(base)
        for override in (
            dict(swapLimit="max"),
            dict(swapBytes="4096"),
            dict(cores=["1,13", "1,13"]),
        ):
            with self.assertRaises(ValueError):
                check_environment({**base, **override})

    def test_wrong_body_bytes_and_trailing_data(self):
        _, component = payment_block([])
        body = [1, 41, b"x"] + [None] * 3 + list(component) + [None] * 2
        encoded = cbor2.dumps([body, b"fixture"])
        block = b"\x82\x07\x85" + encoded + b"\x80\x80\xa0\x80"
        self.assertEqual(header(block, component), (body, encoded))
        for bad in (block + b"\x00", block[:-1] + b"\x81\x00"):
            with self.assertRaisesRegex(ValueError, "body"):
                header(bad, component)

    def setUp(self):
        self.arrivals = [(84, 41, "waiting"), (42, 84, "switch")]
        self.trace = dict(
            marks=[
                [1, "submit", 84],
                [5, "done", 41],
                [7, "submit", 42],
                [11, "push", 42, 900, 6],
                [21, "push", 84, 800, 6],
                [35, "changing", 84, 500, 6],
                [40, "switch", 84, 450, 6],
                [45, "valid", 84, 400, 6],
                [47, "done", 84],
            ],
            phases=[
                [12, 14, 42, "reward.force"],
                [15, 19, 42, "validate.ledger"],
                [25, 30, 84, "validate.ledger"],
            ],
            gc=[[9, 13], [25, 26], [40, 50]],
        )

    def run_trace(self):
        return list(candidates(self.trace, False, self.arrivals))

    def test_two_block_switch_and_overlap(self):
        (row,) = self.run_trace()
        self.assertEqual(row["wholeNs"], 34)
        self.assertEqual(row["lastNs"], 24)
        self.assertEqual(row["selectionNs"], 5)
        self.assertEqual(row["threadBytes"], 500)
        self.assertEqual(row["selectionBytes"], 50)
        self.assertEqual(row["gcNs"], 8)
        self.assertEqual(row["rewardGcNs"], 1)
        self.assertEqual(row["ledgerNs"], 9)
        self.assertEqual(row["forced"], 1)
        with self.assertRaisesRegex(ValueError, "duplicate phase"):
            list(candidates(self.trace, True, self.arrivals))

    def test_markers_checked_separately_in_each_build(self):
        with self.assertRaises(ValueError):
            list(candidates(self.trace, True, self.arrivals, marked=False))
        self.trace["phases"] = self.trace["phases"][:1]
        (row,) = candidates(self.trace, True, self.arrivals, marked=False)
        self.assertEqual(row["forcedSlots"], [42])
        with self.assertRaisesRegex(ValueError, "missing"):
            self.run_trace()

    def test_reject_swapped_or_unmatched_events(self):
        marks = self.trace["marks"]
        for index, field, wrong in (
            (1, 2, 84),
            (3, 2, 84),
            (4, 4, 7),
            (6, 1, "extend"),
            (6, 3, 950),
            (7, 0, 1),
        ):
            with self.subTest(index=index, field=field):
                good = marks[index][field]
                marks[index][field] = wrong
                with self.assertRaises(ValueError):
                    self.run_trace()
                marks[index][field] = good
        marks.pop()
        with self.assertRaisesRegex(ValueError, "unexpected trace"):
            self.run_trace()

    def test_bad_spans(self):
        self.trace["gc"].append([44, 51])
        with self.assertRaisesRegex(ValueError, "collection"):
            self.run_trace()
        self.trace["gc"].pop()
        self.trace["phases"][1][1] = 24
        with self.assertRaisesRegex(ValueError, "boundary"):
            self.run_trace()
