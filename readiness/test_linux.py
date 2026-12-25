"""The Linux comparisons require the same endpoints and balanced order."""

from copy import deepcopy
from pathlib import Path
import unittest

from linux_report import environment, matched, summarize
from linux_tail import outliers, same_inputs
from testnet import read
from linux_trial import BLOCKS, REPEATS


class LinuxEvidence(unittest.TestCase):
    def test_swap_and_order(self):
        modes = ("off", "tx", "stake", "on")
        records = [
            dict(
                trial=i,
                mode=m,
                stage=stage,
                swapLimit="0",
                swapBytes=0,
                pswpin=5,
                pswpout=8,
                nrThrottled=11,
                throttledUs=13,
            )
            for i in range(2)
            for m in (modes if i == 0 else reversed(modes))
            for stage in ("before", "after")
        ]
        records[-1]["pswpout"] += 1
        data = dict(trace=True, observations=records)
        self.assertEqual(environment(data, True)["pswpout"], 1)
        with self.assertRaisesRegex(ValueError, "order"):
            environment(data, False)
        records[4]["swapLimit"] = "max"
        with self.assertRaisesRegex(ValueError, "swap"):
            environment(data, True)
        records.pop()
        with self.assertRaisesRegex(ValueError, "order"):
            environment(data, True)

    def test_must_reach_measured_prefix(self):
        endpoints = {}
        samples = []
        for i in range(2):
            for role in ("relay", "edge"):
                for j in range(REPEATS):
                    for m in (("off", "on") if (i + j) % 2 == 0 else ("on", "off")):
                        endpoints[i, m] = (m, "root", 10000)
                        samples.append(
                            dict(
                                trial=i,
                                repeat=j,
                                role=role,
                                mode=m,
                                tip=m,
                                stakeRoot="root",
                                slot=10000,
                                blocks=BLOCKS + 2,
                                elapsedUs=101 if m == "on" else 100,
                                peakRss=500,
                            )
                        )
        result = matched(samples, endpoints)
        self.assertEqual(result[0]["relay"]["percent"]["medianUs"], 1)
        for field in ("blocks", "slot", "peakRss"):
            changed = deepcopy(samples)
            changed[0][field] = 0
            with self.assertRaisesRegex(ValueError, "chain"):
                matched(changed, endpoints)
        with self.assertRaisesRegex(ValueError, "order"):
            matched(list(reversed(samples)), endpoints)
        endpoints[0, "on"] = ("on", "other", 10000)
        with self.assertRaisesRegex(ValueError, "chain"):
            matched(samples, endpoints)

    def test_same_height_can_contain_different_payments(self):
        def rows(counts):
            return [
                dict(
                    height=h, epoch=0, txs=count, bodyBytes=20, forgeUs=1,
                    producerValidationUs=2, relayValidationUs=3, edgeValidationUs=4,
                )
                for h, count in enumerate(counts)
            ]

        off = rows([1, 2, 2, 1, 3])
        on = rows([1, 1, 2, 2, 3])
        on[4]["relayValidationUs"] = ""
        result = same_inputs(off, on)
        self.assertEqual(result["blocks"], 2)
        self.assertEqual(result["p99"]["relayValidationUs"]["n"], 1)

    def test_gc_overlap_is_clipped_to_the_phase(self):
        sample = dict(
            spans=[[5, "prepare.partial", 100, 1_000_100], [6, "validate.ledger", 1, 2_000_000]],
            gc=[[0, 300], [999_900, 2_000_000]],
        )
        (result,) = outliers(sample)
        self.assertEqual(result["gcOverlapNs"], 400)

    def test_published_linux_comparisons(self):
        folder = Path(__file__).resolve().parents[1] / "results/readiness"
        builds = read(folder / "linux-builds.json")
        self.assertEqual(builds["trace"]["sources"], builds["plain"]["sources"])
        for mode in ("trace", "plain"):
            path = folder / f"linux-{mode}"
            host = read(path / "environment.json")
            self.assertEqual(host["nodeSha256"], builds[mode]["node"])
            self.assertEqual(host["cliSha256"], builds["sha256"]["tools/bin/cardano-cli"])
            self.assertEqual(host["trace"], builds[mode]["commitmentTrace"])
            data = summarize(path, mode == "trace")
            self.assertEqual(data, read(path / "summary.json"))
            self.assertTrue(all(n == 0 for n in data["counters"].values()))
            for trial in data["trials"].values():
                self.assertTrue(all(m["missing"] == 0 for m in trial["timings"].values()))
                if mode == "trace":
                    for stats in trial["diagnostics"].values():
                        if "validate.hit" in stats["phases"]:
                            self.assertEqual(stats["phases"]["validate.hit"]["count"], 1025)
                            self.assertEqual(stats["firstBlockCacheMissEpochs"], [0])

    def test_linux_recovery(self):
        folder = Path(__file__).resolve().parents[1] / "results/readiness"
        fallback = read(folder / "linux-trace/partial.json")
        self.assertEqual(fallback["prepared"], 0)
        self.assertEqual(fallback["stakeMisses"], len(fallback["firstSlots"]))
        self.assertEqual(fallback["active"][2] - fallback["active"][0], 100_000_000)
        self.check_recovery(folder / "linux-plain")

    def test_compact_recovery(self):
        folder = Path(__file__).resolve().parents[1] / "results/readiness"
        self.check_recovery(folder / "validation")

    def check_recovery(self, path):
        cases = read(path / "scenarios.json")
        self.assertIsNone(cases["missing"]["supplied"])
        self.assertIsNotNone(cases["wrong"]["supplied"])
        self.assertNotEqual(cases["wrong"]["supplied"], cases["wrong"]["expected"])
        for name in ("missing", "wrong"):
            self.assertEqual(cases[name]["error"], "InvalidCommitment")
            self.assertEqual(cases[name]["adopted"], 0)
        self.assertTrue(cases["restart"]["replayFromSnapshot"])
        self.assertGreater(cases["restart"]["after"], cases["restart"]["before"])
        fork = cases["fork"]
        self.assertTrue(fork["switched"])
        self.assertLess(fork["commonSlot"], fork["boundary"])
        self.assertGreaterEqual(fork["beforeSlot"], fork["boundary"])
        self.assertGreaterEqual(fork["afterSlot"], fork["boundary"])
        self.assertGreater(fork["rolledBack"], 0)
        forks = read(path / "divergence.json")
        self.assertEqual(len(forks), 3)
        self.assertEqual(len({r["removedPayment"] for r in forks}), 3)
        for row in forks:
            self.assertTrue(row["matchedAfterRestart"])
            self.assertGreater(row["rollbackBlocks"], 0)
            self.assertNotEqual(row["discardedStakeRoot"], row["recoveredStakeRoot"])
            self.assertEqual(row["activeStakeDifference"], 100_000_000)
