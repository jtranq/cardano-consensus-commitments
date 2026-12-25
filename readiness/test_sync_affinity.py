"""Check recorded Linux scheduling conditions without changing the test runner."""

from copy import deepcopy
import unittest

from sync_affinity import check_host, gc_elapsed, validate_plan


class Affinity(unittest.TestCase):
    def setUp(self):
        self.plan = dict(
            roles=dict(off=[1, 2], on=[3, 4], peer=[5, 6], proxy=[7], driver=[8]),
            allowed=list(range(16)),
            topology={str(i): [0, i] for i in range(16)},
            swapLimit="0",
        )
        snap = dict(
            driver=[8],
            swapLimit="0",
            swapBytes=0,
            pswpin=177,
            pswpout=120,
            nrThrottled=8,
            throttledUs=75,
        )
        self.run_data = dict(
            before=deepcopy(snap),
            after=deepcopy(snap),
            link=dict(cpus=[7]),
            swapIn=0,
            swapOut=0,
        )

    def test_physical_cores(self):
        validate_plan(self.plan)
        for cpu in (1, 7):
            bad = deepcopy(self.plan)
            bad["topology"]["8"] = [0, cpu]
            with self.assertRaisesRegex(ValueError, "physical"):
                validate_plan(bad)
        self.plan["allowed"].remove(4)
        with self.assertRaisesRegex(ValueError, "unavailable"):
            validate_plan(self.plan)

    def test_host_changes(self):
        runs = [self.run_data, deepcopy(self.run_data)]
        self.assertEqual(check_host(self.plan, runs)["observations"], 4)
        for field, value in (
            ("driver", [9]),
            ("swapBytes", 4096),
            ("swapLimit", "max"),
            ("nrThrottled", 9),
            ("throttledUs", 76),
            ("pswpin", 178),
            ("pswpout", 121),
        ):
            with self.subTest(field=field):
                bad = deepcopy(runs)
                bad[-1]["after"][field] = value
                with self.assertRaises(ValueError):
                    check_host(self.plan, bad)
        runs[-1]["link"]["cpus"] = [8]
        with self.assertRaisesRegex(ValueError, "proxy"):
            check_host(self.plan, runs)

    def test_swap_between_peers(self):
        later = deepcopy(self.run_data)
        for key in ("before", "after"):
            later[key]["pswpin"] += 1
        with self.assertRaisesRegex(ValueError, "counter"):
            check_host(self.plan, [self.run_data, later])

    def test_gc_time(self):
        self.assertEqual(
            gc_elapsed("  GC      time    2.714s  (  1.412s elapsed)\n"), 1.412
        )
        with self.assertRaises(ValueError):
            gc_elapsed("Total time    5.8s  (  7.6s elapsed)")
