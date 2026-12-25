"""Check branch reconstruction independently of node execution."""

import struct
import unittest

from phases import events

from fork_report import (
    analyze,
    candidates,
    deadlines,
    overlap,
    paired,
    previous_tips,
    FORCE,
)


class Selection(unittest.TestCase):
    def setUp(self):
        self.forged = {
            "g": [None, 0, 1],
            "x": ["g", 1, 2],
            "a": ["g", 1, 3],
            "b": ["a", 2, 4],
        }
        self.events = [
            [10, "g", "push", "g", "g"],
            [11, "g", "valid"],
            [12, "x", "push", "x", "x"],
            [13, "x", "valid"],
            [14, "a", "push", "a", "b"],
            [16, "b", "push", "a", "b"],
            [20, "b", "switch"],
            [21, "b", "valid"],
        ]

    def test_selected_suffix_and_phase_match(self):
        rows = list(candidates(self.events, self.forged))
        self.assertEqual(rows[-1], ([(14, "a", 3), (16, "b", 4)], 21, 1))
        trace = dict(
            events=self.events,
            gc=[[17000, 18000]],
            phases=[
                [us * 1000, us * 1000 + 1000, slot, "validate.ledger"]
                for us, slot in ((10, 1), (12, 2), (14, 3), (16, 4))
            ],
        )
        summary, tips = analyze(trace, self.forged, ["g", "a", "b"], set(), False)
        self.assertEqual(summary["missing"], 1)
        self.assertEqual(summary["missingPushes"], 0)
        self.assertTrue(tips["b"]["switch"])
        self.assertEqual(tips["b"]["us"], 5)
        self.assertEqual(tips["b"]["wholeUs"], 7)
        self.assertEqual(tips["b"]["gcUs"], 1)
        trace["phases"][1][2] = 1
        with self.assertRaisesRegex(ValueError, "slot mismatch"):
            analyze(trace, self.forged, ["g", "a", "b"], set(), False)

    def test_gc_inside_commitment_and_clock_alignment(self):
        trace = dict(
            events=[[10, "g", "push", "g", "g"], [2020, "g", "valid"]],
            gc=[[13000, 1800000]],
            phases=[
                [11000, 12000, 1, "validate.ledger"],
                [12000, 2000000, 1, "validate.tx"],
                [2000000, 2001000, 1, "validate.miss"],
                [2001000, 2002000, 1, "validate.combine"],
            ],
        )
        summary, _ = analyze(trace, self.forged, ["g"], {"g"}, True)
        self.assertEqual(summary["slowWithMsOfMarkers"], 1)
        self.assertEqual(summary["slowWithMajorityGc"], 1)
        self.assertEqual(summary["slowMarksOverMs"][0]["overlappingGcUs"], 1787)
        self.assertEqual(summary["tail"]["deadline"], 1)
        with self.assertRaisesRegex(ValueError, "phase counts"):
            analyze(trace, self.forged, ["g"], set(), False)
        trace["phases"][0][0] = 8000
        summary, _ = analyze(trace, self.forged, ["g"], set(), True)
        self.assertEqual(summary["firstMisalignedSlot"], 1)
        self.assertIsNone(summary["slowWithMsOfGc"])
        self.assertEqual(summary["slow"]["gcUs"], {"count": 0})
        self.assertEqual(summary["slowWithMsInside"], 1)

    def test_reject_incomplete_or_wrong_branch(self):
        for malformed in (
            self.events[:-1],
            self.events[:-2] + self.events[-1:],
            self.events[:3] + self.events[4:],
            self.events[:5] + self.events[6:],
        ):
            with self.assertRaises(ValueError):
                list(candidates(malformed, self.forged))
        self.forged["a"][0] = "x"
        with self.assertRaisesRegex(ValueError, "intersection"):
            list(candidates(self.events, self.forged))

    def test_first_block_strictly_after_deadline(self):
        self.assertEqual(FORCE, 1618)
        self.assertEqual(
            deadlines([dict(slot=i, hash=str(i)) for i in (1618, 1630, 1631, 5619)]),
            {"1630", "5619"},
        )

    def test_inferred_switch_is_checked(self):
        trace = dict(push={"x": 11, "b": 21}, valid={"b": 30, "x": 20})
        self.assertTrue(previous_tips(trace, ["b"])["b"]["switch"])
        with self.assertRaisesRegex(ValueError, "inference"):
            previous_tips(trace, ["b"], dict(b=False))

    def test_compare_same_hash_same_role(self):
        traces = {
            s + r: dict(k=dict(us=x, switch=s == "a"))
            for r in "pr"
            for s, x in zip("abc", (10, 4, 6), strict=True)
        }
        traces["ap"]["other"] = dict(us=1000, switch=True)
        result = paired(traces, {"k"})
        self.assertEqual(result["r"]["all"]["medianUs"], 5)
        self.assertEqual(result["p"]["all"]["count"], 1)
        self.assertEqual(result["p"]["other"]["count"], 0)

    def test_event_clock_offset(self):
        header = (
            b"hdrbhetbetb\0" + struct.pack(">HHII", 43, 16, 0, 0) + b"ete\0hetehdredatb"
        )
        raw = header + struct.pack(">HQIQIH", 43, 500, 0, 42, 900, 65535)
        clock = []
        self.assertEqual(list(events(raw, wall_clock=clock)), [])
        self.assertEqual(clock, [42000000400])

    def test_partial_gc_window(self):
        self.assertEqual(overlap([[1, 6], [9, 12], [13, 19]], [1, 9, 13], 4, 11), 4)
