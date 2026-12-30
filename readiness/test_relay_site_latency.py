from dataclasses import replace
from hashlib import sha256
from struct import pack
import unittest
from unittest.mock import patch

import site_latency as analysis
from site_timing import PASSES, summarize, timings


class RelayComparison(unittest.TestCase):
    def setUp(self):
        self.x = analysis.Block(0, 0, b"x", 1, 0, 1000, 1200)
        self.y = analysis.Block(1, 1, b"y", 3, 1, 2000, 2000)

    def test_match_body_even_at_another_height_and_exclude_empty(self):
        empty = replace(self.x, digest=b"", txs=0)
        control = [self.x, self.y, empty, empty]
        live = [empty, replace(self.y, india=2100), replace(self.x, india=900)]
        row = analysis.matched(control, live)
        self.assertEqual(row["bodies"], 2)
        self.assertEqual(row["transactions"], 4)
        self.assertEqual(row["india"]["medianDifferenceUs"], 0)
        self.assertEqual(row["india"]["slower"], 1)
        self.assertEqual(analysis.matched([empty], [empty])["bodies"], 0)
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            analysis.matched([self.x, self.x], live)

    def test_all_intervals_required(self):
        chain = dict(payments=[], samples=[dict(height=0, txs=0)], headers=[b""])
        with patch("site_latency.read_cbor", return_value=chain):
            for times in ([], [None], [0], [-1], [1.5]):
                with patch("site_latency.read", return_value=dict(latencyUs=times)):
                    with self.assertRaises(ValueError):
                        analysis.observations(analysis.DATA)

    def test_split_on_ratios_with_variable_block_cost(self):
        rows = [
            replace(
                self.x, height=i, india=(3 if i < 13 else 1) * (i + 1), latvia=i + 1
            )
            for i in range(20)
        ]
        self.assertEqual(analysis.split(rows), dict(height=13, before=3, after=1))
        self.assertEqual(analysis.split(rows[3:])["height"], 13)
        with self.assertRaises(ValueError):
            analysis.split(rows[:1])

    def test_cutoffs(self):
        rows = [replace(self.x, india=20000 + i, scripts=9 + i) for i in range(2)]
        result = analysis.window(rows)
        self.assertEqual(result["tenOrMoreScripts"], dict(blocks=1, above20ms=1))
        self.assertEqual(result["above20ms"], 1)
        self.assertEqual(result["indiaP99Us"], 20001)
        self.assertEqual(analysis.group(rows, 4, 9), rows[:1])
        self.assertEqual(analysis.group(rows, 10, None), rows[1:])


class LibraryResults(unittest.TestCase):
    def setUp(self):
        self.checks = [("pool", 2, b"a" * 32), ("block", 1, b"b" * 32)]
        self.raw = pack(">QQ", 1, 2) + b"a" * 32 + pack(">Q", 3) + b"b" * 32

    def test_digest_and_record_framing(self):
        self.assertEqual(timings(self.raw, self.checks), ([1, 2], [3]))
        for raw in (
            self.raw[:8],
            self.raw[:-1],
            self.raw + b"x",
            self.raw.replace(b"a", b"c"),
            self.raw.replace(b"b", b"c"),
        ):
            with self.assertRaises(ValueError):
                timings(raw, self.checks)

    def test_every_pass_uses_expected_input_and_roots(self):
        data = b"trace"
        record = dict(inputSha256=sha256(data).hexdigest(), outputs=[self.raw] * PASSES)
        self.assertEqual(
            summarize(record, data, self.checks)["poolBatches"]["medianP99Ns"], 2
        )
        with self.assertRaises(ValueError):
            summarize(record, b"changed", self.checks)
        record["outputs"].pop()
        with self.assertRaises(ValueError):
            summarize(record, data, self.checks)
        record["outputs"].append(self.raw[:-1])
        with self.assertRaises(ValueError):
            summarize(record, data, self.checks)
