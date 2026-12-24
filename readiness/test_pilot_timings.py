"""Check public timing extraction against the two raw analyser streams."""

import csv
from gzip import open as gzip_open
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from pilot_timings import export, HEADER, joined, ORDER, SAMPLE, timings


class TimingExport(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        for i, name in enumerate(ORDER):
            prefix = self.path / name
            prefix.with_suffix(".csv").write_text(
                f"slot\ttotalTime\tblockBytes\tother\n23\t{i + 1}\t1024\t3\n"
            )
            prefix.with_suffix(".samples").write_bytes(
                SAMPLE.pack(23, 640, 100 + i, bytes(32), bytes(32), bytes(32))
            )

    def test_preserve_order_and_units(self):
        archive = self.path / "timings.csv.gz"
        export(self.path, archive)
        with gzip_open(archive, "rt") as stream:
            header, row = csv.reader(stream)
        self.assertEqual(header, HEADER)
        self.assertEqual(list(map(int, row)), [640, 23, 3, 1, 100, 2, 101, 3, 102, 4, 103])

    def test_truncated_or_extra_samples(self):
        prefix = self.path / ORDER[0]
        path = prefix.with_suffix(".samples")
        data = path.read_bytes()
        for bad in (data[:-1], data + b"x"):
            path.write_bytes(bad)
            with self.assertRaises(ValueError):
                list(timings(prefix))

    def test_mismatched_blocks(self):
        row = ((640, 23, 3), (1, 0))
        for other in ([], [((640, 23, 2), (1, 0))], [((640, 24, 3), (1, 0))]):
            with self.assertRaises(ValueError):
                list(joined([[row], other]))
        with self.assertRaises(ValueError):
            list(joined([[row, row], [row, row]]))
