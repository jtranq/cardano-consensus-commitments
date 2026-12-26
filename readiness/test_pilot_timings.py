"""Check public timing extraction against the two raw analyser streams."""

import csv
from gzip import open as gzip_open
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from pilot import ENCODER_ORDER, REFERENCE, ROOT, digest
from pilot_timings import (
    encoder_summary,
    epoch_misses,
    export,
    HEADER,
    joined,
    ORDER,
    run_order,
    SAMPLE,
    timings,
    upper_median,
)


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

    def test_balanced_order(self):
        state = dict(
            encoder=True,
            order=ENCODER_ORDER,
            verified=True,
            referenceSha256=digest(REFERENCE),
            inputsSha256=digest(ROOT / "readiness/inputs.sha256"),
        )
        self.assertEqual(run_order(state), ENCODER_ORDER)
        self.assertEqual(len(ENCODER_ORDER), 16)
        self.assertEqual(
            [int(name[0]) for name in ENCODER_ORDER[::2] if name.endswith("-on")], [2, 4, 5, 6]
        )
        for i in range(8):
            self.assertEqual(set(ENCODER_ORDER[2 * i : 2 * i + 2]), {f"{i}-on", f"{i}-off"})
        for bad in (ORDER, ENCODER_ORDER[:-1], ENCODER_ORDER[::-1]):
            with self.assertRaises(ValueError):
                run_order(state | dict(order=bad))

    def test_interrupted_series_requires_complete_prefix(self):
        state = dict(
            encoder=True,
            order=ENCODER_ORDER,
            verified=False,
            referenceSha256=digest(REFERENCE),
            inputsSha256=digest(ROOT / "readiness/inputs.sha256"),
            samples={name: dict(complete=(i < 15)) for i, name in enumerate(ENCODER_ORDER)},
        )
        with self.assertRaises(ValueError):
            run_order(state)
        self.assertEqual(run_order(state, interrupted=True), ENCODER_ORDER[:14])
        state["samples"]["7-on"]["complete"] = True
        with self.assertRaises(ValueError):
            run_order(state, interrupted=True)
        state["samples"]["1-off"]["complete"] = False
        with self.assertRaises(ValueError):
            run_order(state, interrupted=True)

    def test_paired_bound_and_paging(self):
        values = [0, 2, 3, 1, -2, -3, -4, -1]
        self.assertEqual(upper_median(values), dict(upper=2, coverage=247 / 256, rank=7))
        self.assertIsNone(upper_median(values[:4])["upper"])
        self.assertIsNone(upper_median([])["upper"])
        state = {
            "samples": {
                name: dict(host=dict(pagingObserved=name == "1-on")) for name in ENCODER_ORDER
            }
        }
        summary = {
            "runs": [
                dict(delta=dict(replayPercent=v, peakRssPercent=v, validationP99DeltaMs=v))
                for v in values
            ]
        }
        report = encoder_summary(state, summary)
        self.assertEqual(report["allPairs"]["replayPercent"]["misses"], 3)
        self.assertEqual(report["allPairs"]["peakRssPercent"]["misses"], 2)
        self.assertEqual(report["pairsWithoutHostPaging"], [0, 2, 3, 4, 5, 6, 7])
        self.assertEqual(report["withoutHostPaging"]["validationP99DeltaMs"]["upper"], 3)

    def test_epoch_misses_use_matched_arms_and_inclusive_limit(self):
        measurements = {
            "0-off": (2_000_000, 2_000_000),
            "0-on": (2_999_999, 2_900_000),
            "1-on": (4_000_000, 3_900_000),
            "1-off": (3_000_000, 2_999_000),
        }
        self.assertEqual(
            epoch_misses(642, measurements),
            [
                dict(
                    epoch=642,
                    pair=1,
                    validationP99DeltaNs=1_000_000,
                    ledgerOnlyP99DeltaNs=901_000,
                )
            ],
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
