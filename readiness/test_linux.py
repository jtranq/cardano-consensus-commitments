"""The Linux comparisons require the same endpoints and balanced order."""

from copy import deepcopy
import unittest

from linux_report import environment, matched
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
