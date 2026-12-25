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

    def test_host_activity_is_separate_from_swap_in_the_allocation(self):
        run = deepcopy(self.run_data)
        run["after"]["pswpin"] += 4
        run["swapIn"] = 3
        result = check_host(self.plan, [run], report_host_swap=True)
        self.assertEqual(result["hostSwapPages"], dict(pswpin=4, pswpout=0))
        with self.assertRaises(ValueError):
            check_host(self.plan, [run])
        run["swapIn"] = 5
        with self.assertRaises(ValueError):
            check_host(self.plan, [run], report_host_swap=True)
        run["swapIn"] = 0
        run["after"]["swapBytes"] = 4096
        with self.assertRaises(ValueError):
            check_host(self.plan, [run], report_host_swap=True)

    def test_gc_time(self):
        self.assertEqual(
            gc_elapsed("  GC      time    2.714s  (  1.412s elapsed)\n"), 1.412
        )
        with self.assertRaises(ValueError):
            gc_elapsed("Total time    5.8s  (  7.6s elapsed)")

    def test_costs_use_paired_changes(self):
        from long_sync_report import peer_costs, sync_order

        runs = []
        for i, role, mode in sync_order():
            value = (i + 1) * 100
            if mode == "on":
                value += i + 1
            if mode == "repeat":
                value *= 2
            runs.append(
                dict(
                    trial=i,
                    role=role,
                    mode=mode,
                    link=dict(bytes=value),
                    cpuSeconds=value,
                    gcSeconds=value,
                    peakRss=value,
                )
            )
        costs = list(peer_costs(runs))
        self.assertEqual(len(costs), 8)
        for _, _, delta, pct in costs:
            self.assertEqual(delta, 3.5)
            self.assertEqual(pct, dict(min=1, median=1, max=1))

    def test_published_linux_repeat(self):
        from pathlib import Path
        import cbor2
        from long_sync import BLOCKS, read_cbor
        from long_sync_report import measurements, read

        base = Path(__file__).resolve().parents[1] / "results/readiness"
        linux, mac = base / "linux-sync", base / "long-sync"
        self.assertEqual(
            (mac / "traffic.csv").read_bytes(), (linux / "traffic.csv").read_bytes()
        )

        def schedule(folder):
            for raw in read_cbor(folder, "on"):
                header, _ = cbor2.loads(raw)
                yield header[1], header[6]

        reference = list(schedule(mac))
        self.assertEqual(len(reference), BLOCKS)
        self.assertEqual(reference, list(schedule(linux)))
        saved = read(linux / "summary.json")
        stats = measurements(linux, saved["chains"])
        self.assertEqual(stats, {k: saved[k] for k in stats})
        self.assertEqual(stats["peers"], 36)
        self.assertEqual(stats["missingEvents"], 0)
        plan = read(linux / "environment.json")["isolation"]
        runs = read(linux / "runs.json")
        self.assertEqual(check_host(plan, runs), saved["isolation"])
        self.assertEqual(saved["isolation"]["observations"], 72)
        for r in runs:
            self.assertGreater(r["gcSeconds"], 0)
            self.assertGreater(r["cpuSeconds"], 0)
