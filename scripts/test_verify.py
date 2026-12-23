"""Negative checks for the published inclusion example."""

import gzip
import csv
import json
from pathlib import Path
import unittest

from verify import verify
from vectors import index, rows, combine, u64


class TestProof(unittest.TestCase):
    def setUp(self):
        directory = Path(__file__).resolve().parents[1] / "results"
        self.example = json.loads((directory / "example.json").read_text())
        with gzip.open(directory / "combined.roots.csv.gz", "rt") as f:
            actual = {int(r["slot"]): bytes.fromhex(r["root"]) for r in csv.DictReader(f)}
        self.root = actual[self.example["slot"]]

    def test_valid(self):
        verify(self.example, self.root)

    def test_root_is_external(self):
        with self.assertRaises(ValueError):
            verify(self.example, bytes(32))

    def test_each_field_is_bound(self):
        for field, value in self.example.items():
            with self.subTest(field=field):
                altered = self.example.copy()
                if isinstance(value, int):
                    altered[field] += 1
                else:
                    altered[field] = ("0" if value[0] != "0" else "1") + value[1:]
                with self.assertRaises(ValueError):
                    verify(altered, self.root)

    def test_framing(self):
        for field in ["stakeProof", "txProof", "outputProof"]:
            for invalid in ["", self.example[field][:-2], self.example[field] + "00"]:
                with self.subTest(field=field):
                    with self.assertRaises(ValueError):
                        verify({**self.example, field: invalid}, self.root)

    def test_haskell_vector(self):
        ids = [bytes([i])*32 for i in range(1, 6)]
        ledger = index([(ids[0]+b"\0\0", b"a"), (ids[0]+b"\0\1", b"b"), (b"\xff"*34, b"c")])
        stake = rows(4, [ids[0][:28]+u64(20), ids[1][:28]+u64(30)], 50)
        root = combine(764824073, 206236815, 675, rows(1, ids), ledger, stake)
        self.assertEqual(root.hex(), "10ffd841d05fa5dd1a397d680fc88176a0b586e9ff8c8d95526b424fee26c67d")


if __name__ == "__main__":
    unittest.main()
