"""Regression checks for the matched mainnet replays."""

from itertools import permutations
from pathlib import Path
from struct import pack
import tempfile
import unittest

from gc_report import comparison, matched, overlapping
from gc_trial import ORDERS, check_environment, timeline


def eventlog(records):
    widths = {19: 65535, **dict.fromkeys(range(200, 206), 0)}
    header = b"hdrbhetb" + b"".join(
        b"etb\0" + pack(">HHII", kind, size, 0, 0) + b"ete\0" for kind, size in widths.items()
    )
    data = b""
    for kind, when, value in records:
        data += pack(">HQ", kind, when)
        if kind == 19:
            data += pack(">H", len(value)) + value
    return header + b"hetehdredatb" + data + b"\xff\xff"


class Trial(unittest.TestCase):
    def test_balanced_order(self):
        self.assertCountEqual(ORDERS, ["".join(p) for p in permutations("ABX")])

    def test_interleaved_buffers(self):
        records = [
            (19, 20, b"trial.begin"),
            (19, 21, b"irrelevant"),
            (19, 30, b"trial.end"),
            (200, 15, None),
            (202, 25, None),
            (203, 26, None),
            (201, 32, None),
            (204, 35, None),
            (205, 40, None),
        ]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "test.eventlog"
            path.write_bytes(eventlog(records))
            blocks, spans = timeline(path, 1)
            self.assertEqual(blocks, [(20, 30)])
            self.assertEqual(spans, [("mark", 15, 32), ("sync", 25, 26), ("sweep", 35, 40)])
            with self.assertRaisesRegex(ValueError, "missing ledger"):
                timeline(path, 2)
            path.write_bytes(eventlog(records[:-1]))
            with self.assertRaisesRegex(ValueError, "unterminated"):
                timeline(path, 1)

    def test_budget_limited_mark_with_duplicate_sync_markers(self):
        records = [
            (19, 1, b"trial.begin"),
            (200, 2, None),
            (201, 3, None),
            (202, 4, None),
            (202, 5, None),
            (200, 6, None),
            (203, 7, None),
            (203, 8, None),
            (19, 9, b"trial.end"),
        ]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "test.eventlog"
            path.write_bytes(eventlog(records))
            blocks, spans = timeline(path, 1)
            self.assertEqual(blocks, [(1, 9)])
            self.assertEqual(spans, [("mark", 2, 3), ("sync", 4, 8)])
            path.write_bytes(eventlog(records[:-2]))
            with self.assertRaisesRegex(ValueError, "incomplete collector"):
                timeline(path, 1)
            path.write_bytes(eventlog([*records, (200, 10, None)]))
            with self.assertRaisesRegex(ValueError, "unterminated"):
                timeline(path, 1)

    def test_partial_overlaps_and_boundaries(self):
        blocks = [(0, 10), (10, 20), (20, 30), (30, 40), (40, 50)]
        spans = [(23, 30), (10, 22), (19, 25), (41, 42)]
        self.assertEqual(list(overlapping(blocks, spans)), [False, True, True, False, True])
        with self.assertRaises(ValueError):
            list(overlapping(blocks, [(11, 9)]))

    def test_matched_exclusions(self):
        slots = [2, 5, 6, 7]
        group = [
            (slots, [50, 30, 10, 1], [True, False, False, False]),
            (slots, [40, 20, 30, 2], [False, False, True, False]),
            (slots, [20, 70, 30, 3], [False, True, True, False]),
        ]
        row = matched(group)
        self.assertEqual(row["p99Ns"], [50, 40, 70])
        self.assertEqual(row["outsideNs"], [1, 2, 3])
        self.assertEqual(row["retainedBlocks"], 1)
        self.assertEqual(row["overlappingBlocks"], [1, 1, 2])
        group[1] = ([2, 4, 6, 7], *group[1][1:])
        with self.assertRaisesRegex(ValueError, "different block sequences"):
            matched(group)

    def test_control_mean_before_percent_change(self):
        result = comparison([100, 200, 180], True)
        self.assertEqual(result, dict(BminusA=100, XminusA=80, XminusB=-10, XminusMean=20))
        self.assertEqual(comparison([1_000_000, 3_000_000, 1_500_000], False)["XminusMean"], -0.5)

    def test_environment(self):
        cg = dict(swapBytes=0, events={"oom": 0}, throttledUs=0)
        sample = dict(
            before={"SwapTotal": 0},
            after={"SwapTotal": 0},
            host={"pagingObserved": False},
            cgroupBefore=cg,
            cgroupAfter=cg,
        )
        check_environment(sample)
        for key, value in [
            ("before", {"SwapTotal": 1}),
            ("after", {"SwapTotal": 1}),
            ("host", {"pagingObserved": True}),
            ("cgroupAfter", dict(cg, swapBytes=100)),
            ("cgroupBefore", dict(cg, throttledUs=1)),
            ("cgroupAfter", dict(cg, events={"oom": 1})),
        ]:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                check_environment({**sample, key: value})
