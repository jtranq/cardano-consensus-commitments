"""Exercise the cloud pilot without a cloud account or a mainnet download."""

from pathlib import Path
from contextlib import ExitStack
import json
import time
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pilot
from readiness_report import process, SAMPLE
from replay_mainnet import replay, FINAL


class Pilot(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)

    def linux(self, ticks, steal, swapped):
        (self.path / "stat").write_text(f"cpu  {ticks} 0 0 1 0 0 0 {steal} 0 0\n")
        (self.path / "vmstat").write_text(f"pswpin 0\npswpout {swapped}\npgmajfault 10\n")
        (self.path / "meminfo").write_text("MemAvailable: 52000000 kB\nMemTotal: 65000000 kB\n")
        return pilot.counters(self.path)

    def test_swap_and_steal(self):
        start = self.linux(100, 2, 0)
        self.assertEqual(start["MemAvailable"], 52000000 * 1024)
        trial = pilot.window(start, self.linux(199, 3, 0))
        self.assertEqual(trial["stealPercent"], 1)
        self.assertFalse(trial["pagingObserved"])
        self.assertTrue(pilot.window(start, self.linux(199, 3, 1))["pagingObserved"])
        with self.assertRaises(ValueError):
            pilot.window(start, start)

    def test_warmup_ignores_clock_only(self):
        for mode, ns in (("original", 10), ("root", 20)):
            (self.path / f"warmup-{mode}.samples").write_bytes(
                SAMPLE.pack(1, 2, ns, b"a" * 32, b"b" * 32, b"c" * 32)
            )
            (self.path / f"warmup-{mode}.pools").write_bytes(b"same")
        pilot.verify_smoke(self.path, 1)
        item = self.path / "warmup-root.samples"
        item.write_bytes(item.read_bytes()[:-1] + b"x")
        with self.assertRaisesRegex(ValueError, "disagrees"):
            pilot.verify_smoke(self.path, 1)

    def test_replay_sequence(self):
        for i in (0, 1):
            shutil.copyfile(pilot.REFERENCE, self.path / f"{i}-on.csv")
        pilot.compare_reference(self.path)
        bad = self.path / "1-on.csv"
        bad.write_text(bad.read_text().rstrip()[:-1] + "x\n")
        with self.assertRaisesRegex(ValueError, "epoch commitments"):
            pilot.compare_reference(self.path)

    def test_gnu_time(self):
        log = self.path / "linux.log"
        log.write_text(f"""[12s] Started LedgerApply
replay_ns=1000001
[34s] Done
ImmutableDB tip: {FINAL}
1,024 bytes allocated in the heap
1,001 bytes maximum residency
    Maximum resident set size (kbytes): 23456
process_seconds=35.403
""")
        self.assertEqual(process(log)["peakRss"], 23456 * 1024)

    def test_timeout_and_mode(self):
        ledger = self.path / "full/db/ledger/191116786"
        ledger.mkdir(parents=True)
        for kind in ("state", "tables", "meta"):
            (ledger / kind).touch()
        with patch("replay_mainnet.subprocess.run") as child:
            with self.assertRaises(TimeoutError):
                replay(
                    "binary", self.path, self.path / "expired", True, 1, root_only=True, timeout=0
                )
            child.assert_not_called()
            child.return_value.returncode = 1
            for mode, enabled, fast in (
                ("encoder", True, True),
                ("on", True, False),
                ("off", False, True),
                ("root", True, True),
            ):
                with self.assertRaisesRegex(RuntimeError, "incomplete ledger replay"):
                    replay(
                        "binary",
                        self.path,
                        self.path / mode,
                        enabled,
                        1,
                        root_only=fast,
                        encoder=mode == "encoder",
                        timeout=100,
                    )
                self.assertEqual(
                    child.call_args.args[0][:3], ["timeout", "--kill-after=30s", "100"]
                )
                self.assertEqual(
                    child.call_args.kwargs["env"]["CARDANO_COMMITMENT_BENCH"], "readiness-" + mode
                )

    def test_encoder_stops_on_throttling_or_memory_pressure(self):
        clean = dict(swapMax="0", swapBytes=0, throttledUs=0, events={"oom": 0})
        pilot.check_cgroup(clean, clean)
        for delta in (
            dict(swapMax="max"),
            dict(swapBytes=1),
            dict(throttledUs=1),
            dict(events={"oom": 1}),
        ):
            with self.assertRaises(ValueError):
                pilot.check_cgroup(clean, clean | delta)

    def test_monitored_paging(self):
        clean = dict(
            swapMax="0", swapBytes=0, throttledUs=0, events={"oom": 0}, pswpin=0, pswpout=0
        )
        other = clean | dict(swapMax="max")
        with self.assertRaises(ValueError):
            pilot.check_cgroup(clean, other)
        pilot.check_cgroup(clean, other, track_paging=True)
        for field in ("pswpin", "pswpout", "swapBytes", "throttledUs"):
            with self.assertRaises(ValueError):
                pilot.check_cgroup(clean, other | {field: 1}, track_paging=True)
        with self.assertRaises(KeyError):
            pilot.check_cgroup(clean, {}, track_paging=True)

    def test_all_encoder_sequences_are_checked(self):
        for i in range(8):
            shutil.copyfile(pilot.REFERENCE, self.path / f"{i}-on.csv")
        pilot.compare_reference(self.path, rounds=8)
        bad = self.path / "7-on.csv"
        bad.write_text(bad.read_text().rstrip()[:-1] + "x\n")
        with self.assertRaisesRegex(ValueError, "epoch commitments"):
            pilot.compare_reference(self.path, rounds=8)

    def test_pilot_keeps_failed_run_and_stops_on_swap(self):
        binary = self.path / "binary"
        binary.touch()
        output = self.path / "trial"
        (self.path / "cpuinfo").write_text("model name : test\n")
        samples = [self.linux(i + 1, 0, int(i == 6)) for i in range(7)]
        epochs = [dict(blocks=638103, ancestor=pilot.INITIAL, tip=pilot.FINAL)]
        with ExitStack() as stack:
            stack.enter_context(patch.object(pilot, "PROCS", self.path))
            stack.enter_context(
                patch.object(pilot.os, "sched_getaffinity", return_value={0}, create=True)
            )
            stack.enter_context(patch.object(pilot.platform, "system", return_value="Linux"))
            stack.enter_context(
                patch.object(pilot.shutil, "which", return_value="/usr/bin/timeout")
            )
            stack.enter_context(
                patch.object(
                    pilot.shutil,
                    "disk_usage",
                    return_value=type("Usage", (), {"free": 5 * 2**30}),
                )
            )
            stack.enter_context(patch.object(pilot, "counters", side_effect=samples))
            stack.enter_context(patch.object(pilot, "audit", return_value=epochs))
            stack.enter_context(patch.object(pilot, "verify_smoke"))
            stack.enter_context(patch.object(pilot, "process", return_value={"peakRss": 100}))
            calls = stack.enter_context(patch.object(pilot, "replay"))
            with self.assertRaisesRegex(RuntimeError, "swap activity"):
                pilot.run(binary, self.path, output, time.time() + 3600)
        self.assertEqual(
            [c.args[2].name for c in calls.call_args_list],
            ["warmup-original", "warmup-root", "0-off"],
        )
        state = json.loads((output / "results/pilot.json").read_text())
        self.assertFalse(state["verified"])
        self.assertTrue(state["samples"]["0-off"]["host"]["pagingObserved"])
        self.assertEqual(state["samples"]["0-off"]["process"]["peakRss"], 100)
