"""Cross-check the small published dataset without fetching the mainnet archive."""

import csv
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from network_report import report
from readiness_report import compare, FIRST, END

DATA = Path(__file__).resolve().parents[1] / "results/readiness"


class Evidence(unittest.TestCase):
    def test_mainnet_window(self):
        summary = json.loads((DATA / "summary.json").read_text())
        (pair,) = summary["runs"]
        self.assertEqual(pair["delta"], compare(pair["on"], pair["off"]))
        epochs = {}
        for mode in ("on", "off"):
            with (DATA / f"0-{mode}.csv").open() as f:
                rows = list(csv.DictReader(f))
            self.assertEqual([int(r["epoch"]) for r in rows], list(range(FIRST, END)))
            for key in ("transactions", "blocks", "blockBytes"):
                self.assertEqual(sum(int(r[key]) for r in rows), summary[key])
            self.assertEqual(sum(int(r["hookNs"]) for r in rows), pair[mode]["hookNs"])
            epochs[mode] = [
                (r["firstSlot"], r["lastSlot"], r["tip"], r["stakeRoot"], r["activeStake"])
                for r in rows
            ]
        self.assertEqual(epochs["on"], epochs["off"])

    def test_root_only_workload(self):
        with (DATA / "root-cost.csv").open() as f:
            rows = list(csv.DictReader(f))
        workload = {}
        for row in rows:
            key = (row["iteration"], row["mode"])
            workload.setdefault(key, []).append((row["epoch"], row["blocks"], row["transactions"]))
        self.assertEqual(
            set(workload), {(str(i), mode) for i in range(4) for mode in ("Both", "RootOnly")}
        )
        with (DATA / "0-on.csv").open() as f:
            expected = [(r["epoch"], r["blocks"], r["transactions"]) for r in csv.DictReader(f)]
        for observed in workload.values():
            self.assertEqual(observed, expected)

    def test_recompute_live_report(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp) / "data"
            shutil.copytree(DATA / "network", folder)
            original = (folder / "network.json").read_bytes()
            report(folder, 2, 2)
            self.assertEqual((folder / "network.json").read_bytes(), original)
            path = folder / "chains.json"
            trials = json.loads(path.read_text())
            trials[0]["frozenStakeRoot"] = "different stake"
            path.write_text(json.dumps(trials))
            with self.assertRaisesRegex(ValueError, "retained chain"):
                report(folder, 2, 2)

    def test_rejection_and_recovery_records(self):
        cases = json.loads((DATA / "network/scenarios.json").read_text())
        for name in ("wrong", "missing"):
            result = cases[name]
            self.assertEqual(result["error"], "InvalidCommitment")
            self.assertEqual((result["rejectedHeight"], result["adopted"]), (0, 0))
            self.assertNotEqual(result["supplied"], result["expected"])
        self.assertTrue(cases["restart"]["replayFromSnapshot"])
        self.assertGreater(cases["restart"]["after"], cases["restart"]["before"])
        self.assertTrue(cases["fork"]["switched"])
        runs = json.loads((DATA / "network/divergence.json").read_text())
        self.assertEqual(len({r["removedPayment"] for r in runs}), 3)
        for case in runs:
            self.assertTrue(case["matchedAfterRestart"])
            self.assertEqual(case["activeStakeDifference"], 100_000_000)
            self.assertNotEqual(case["recoveredStakeRoot"], case["discardedStakeRoot"])
            self.assertTrue(0 < case["rollbackBlocks"] <= 120)
            self.assertGreater(case["recovered"]["block"], case["discarded"]["block"])
            self.assertLess(case["commonSlot"], case["epochLength"])
            for point in ("discarded", "recovered"):
                self.assertEqual(case[point]["slot"] // case["epochLength"], 2)
