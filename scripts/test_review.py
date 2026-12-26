"""Failures that must prevent a review snapshot from passing validation."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import check_review as review


class Review(unittest.TestCase):
    def test_changed_artifact(self):
        with (
            TemporaryDirectory() as directory,
            patch.object(review, "ROOT", Path(directory).resolve()),
        ):
            path = review.ROOT / "sample"
            path.write_bytes(b"original")
            index = review.ROOT / "SHA256SUMS"
            index.write_text(f"{review.digest(path)}  sample\n")
            self.assertEqual(review.checksums(index), {path})
            path.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "changed artifact"):
                review.checksums(index)

    def test_broken_section(self):
        with (
            TemporaryDirectory() as directory,
            patch.object(review, "ROOT", Path(directory).resolve()),
        ):
            page = review.ROOT / "README.md"
            page.write_text("# Root\n[Example](#root)\n")
            review.links(page)
            page.write_text("# Renamed\n[Example](#root)\n")
            with self.assertRaisesRegex(ValueError, "broken section"):
                review.links(page)

    def test_wrong_consensus_pin_even_when_both_builds_exist(self):
        m = json.loads(review.INDEX.read_bytes())
        actual = m["profiles"]["compact"]["revisions"]
        other = m["profiles"]["validate-compact"]["revisions"]
        actual["privateConsensus"] = other["privateConsensus"]
        with self.assertRaisesRegex(ValueError, "source pin mismatch"):
            review.check_pins(m, "compact", "devnet/build.sh")
