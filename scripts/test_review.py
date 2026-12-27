"""Failures that must prevent a review snapshot from passing validation."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import check_review as review


class Review(unittest.TestCase):
    def test_published_checks_match_manifest_profiles(self):
        evidence = json.loads(review.INDEX.read_bytes())["evidence"]
        report = (review.ROOT / "results/benchmarks.md").read_text()
        table = report.split("## Evidence by build\n", 1)[1].split("\n## ", 1)[0]
        rows = [line for line in table.splitlines() if line.startswith("| ")][2:]
        published = {}
        for row in rows:
            _, profiles, _, name = (field.strip() for field in row.strip("|").split("|"))
            name = name.strip("`")
            self.assertNotIn(name, published)
            published[name] = [item.strip(" `") for item in profiles.split(",")]
        self.assertEqual(published, {k: v["profiles"] for k, v in evidence.items()})

    def test_interrupted_replay_overview(self):
        folder = review.ROOT / "results/readiness/encoder-replay"
        pilot = json.loads((folder / "pilot.json").read_bytes())
        pairs = json.loads((folder / "summary.json").read_bytes())["runs"]
        self.assertEqual(len(pairs), 7)
        samples = pilot["samples"]
        control, enabled = pilot["order"][-2:]
        self.assertEqual((control, enabled), ("7-off", "7-on"))
        self.assertTrue(samples[control]["complete"])
        self.assertFalse(samples[enabled]["complete"])
        self.assertAlmostEqual(samples[control]["process"]["replayNs"] / 1e9, 2525.2, places=1)
        for name in pilot["order"][:-2]:
            self.assertTrue(samples[name]["complete"])
            self.assertGreater(samples[name]["host"]["swapInPages"], 0)

        overview = (
            (review.ROOT / "results/benchmarks.md").read_text().split("## Research history")[0]
        )
        (row,) = [line for line in overview.splitlines() if line.startswith("| [Full replay]")]
        self.assertIn("eighth enabled pass was interrupted after its control completed", row)

    def test_recovery_requires_a_winning_branch_after_restart(self):
        source = review.ROOT / "results/readiness/validation"
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "scenarios.json").write_bytes((source / "scenarios.json").read_bytes())
            records = json.loads((source / "divergence.json").read_bytes())
            for field in (dict(rollbackBlocks=0), dict(matchedAfterRestart=False),
                          dict(recovered=records[0]["discarded"])):
                changed = [records[0] | field, *records[1:]]
                (folder / "divergence.json").write_text(json.dumps(changed))
                with self.assertRaisesRegex(ValueError, "stake-changing fork"):
                    review.check_scenarios(folder)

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

    def test_guide_links_resolve_from_their_own_directory(self):
        with (
            TemporaryDirectory() as directory,
            patch.object(review, "ROOT", Path(directory).resolve()),
        ):
            guide = review.ROOT / "review/guide.md"
            guide.parent.mkdir()
            (review.ROOT / "README.md").write_text("# Project\n")
            guide.write_text("[Project](../README.md#project)\n")
            review.links(guide)
            guide.write_text("[Project](README.md#project)\n")
            with self.assertRaisesRegex(ValueError, "missing target"):
                review.links(guide)

    def test_upstream_must_match_unmodified_sources(self):
        m = json.loads(review.INDEX.read_bytes())
        m["sources"]["codec"]["baseline"] = m["profiles"]["integrated"]["revisions"]["codec"]
        with self.assertRaisesRegex(ValueError, "modified control ledger"):
            review.check_pins(m, "upstream", "devnet/build.sh")

    def test_forge_profiles_use_the_same_probe(self):
        m = json.loads(review.INDEX.read_bytes())
        m["profiles"]["integrated-forge"]["revisions"]["forgeMeter"] = "1" * 40
        with self.assertRaisesRegex(ValueError, "source pin mismatch"):
            review.check_pins(m, "integrated-forge", "devnet/build.sh")

    def test_wrong_consensus_pin_even_when_both_builds_exist(self):
        m = json.loads(review.INDEX.read_bytes())
        actual = m["profiles"]["compact"]["revisions"]
        other = m["profiles"]["validate-compact"]["revisions"]
        actual["privateConsensus"] = other["privateConsensus"]
        with self.assertRaisesRegex(ValueError, "source pin mismatch"):
            review.check_pins(m, "compact", "devnet/build.sh")
