"""Guard the experimental controls and the validation timing boundaries."""

from collections import Counter
from itertools import pairwise, permutations
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path

import cbor2

from relay_replay import (
    LIMIT,
    PRIMARY,
    TRACE,
    WINDOW,
    ORIGINAL_WINDOW,
    boundary,
    check_headers,
    CONFIG,
    restore,
    schedule,
    schedule_digest,
    classify,
    design,
    diagnostic_order,
    frames,
    body_parts,
)
from relay_report import MS, check_run, compare, diagnostic, intervention, stats


class Relay(unittest.TestCase):
    def test_order_balance(self):
        designs = [list(design(i)) for i in range(24)]
        for orders in designs:
            for position in zip(*orders, strict=True):
                self.assertEqual(Counter(position), Counter(PRIMARY))
            self.assertEqual(
                Counter(pair for row in orders for pair in pairwise(row)),
                Counter(permutations(PRIMARY, 2)),
            )
        for position in zip(*designs, strict=True):
            self.assertEqual(Counter(position), Counter(permutations(PRIMARY)))
        self.assertEqual(
            Counter(diagnostic_order(i) for i in range(24)),
            Counter(permutations(TRACE)),
        )

    def test_single_slot_intervention(self):
        for window in (WINDOW, ORIGINAL_WINDOW):
            self.assertEqual(
                [
                    classify(n, window)
                    for n in (window, window + 1, 2 * window, 2 * window + 1)
                ],
                [0, 1, 1, 2],
            )
        plan = [(i, [i]) for i in range(130)]
        at, after = [boundary(plan, late) for late in (False, True)]
        self.assertEqual(at[:-1], after[:-1])
        self.assertEqual(at[-1], (LIMIT, [129]))
        self.assertEqual(after[-1], (LIMIT + 1, [129]))
        with self.assertRaisesRegex(ValueError, "prefix"):
            intervention({"0-deadline": ([b"a"], {}), "0-late": ([b"b"], {})})

    def test_header_binding(self):
        _, (size, digest), _ = body_parts([])
        body = [0, 1, None, None, None, None, size, digest, None, None]

        def check(fields, mode="off"):
            return list(
                check_headers(
                    [(1, [])], mode, [cbor2.dumps([fields, b"sig"])], bytes(32)
                )
            )

        self.assertEqual(check(body)[0][0], 1)
        files = {"off": {n: b"{}" for n in CONFIG}}
        args = files, [(1, [])], "off", [cbor2.dumps([body, b"sig"])], bytes(32)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "input"
            restore(path, *args)
            expected = schedule_digest(*args)
            self.assertEqual(schedule(path), expected)
            (path / "1.block").write_bytes(b"changed")
            self.assertNotEqual(schedule(path), expected)
        for key, value in [
            (0, 1),
            (1, 2),
            (2, bytes(32)),
            (6, size + 1),
            (7, bytes(32)),
        ]:
            corrupt = body.copy()
            corrupt[key] = value
            with self.assertRaises(ValueError):
                check(corrupt)
        for mode in ("on", "tx", "stake"):
            with self.assertRaises(ValueError):
                check(body, mode)

    def test_trial_identity(self):
        guest = dict(swapKiB=0, steal=0, pswpin=0, pswpout=0, ticks=32)
        row = dict(
            mode="off",
            label="repeat",
            build="stock",
            schedule="legacy",
            start=10,
            end=50,
            elapsedNs=38,
            before=guest,
            after=guest | dict(ticks=44),
            marks=[[37]],
            gc=[[7, 9]],
        )

        def verify(r):
            return check_run(r, ("stock", "repeat"), "legacy", 8)

        self.assertEqual(verify(row), (0, 12))
        for change in [
            dict(build="candidate"),
            dict(mode="on"),
            dict(schedule="different"),
            dict(label="upstream"),
            dict(start=8),
            dict(elapsedNs=36),
            dict(gc=[[8, 55]]),
            dict(after=guest | dict(pswpin=1)),
        ]:
            with self.assertRaises(ValueError):
                verify(row | change)

    def test_paired_percentiles(self):
        samples = [
            dict(slot=i, wholeNs=i + 1, threadBytes=500, gcNs=0) for i in range(130)
        ]
        self.assertEqual(stats(samples)["p99Ns"], 129)
        pairs = [
            {
                k: dict(
                    p99Height=1,
                    threadBytes=100 + int(k == "enabled"),
                    p99GcNs=MS if k == "enabled" else 0,
                    p99Ns=4 * MS + (diff if k == "enabled" else 0),
                )
                for k in PRIMARY
            }
            for diff in (-MS, MS, MS, 4 * MS)
        ]
        contrasts = compare([pairs])
        self.assertEqual(contrasts["enabledVsUpstream"]["passes"]["atLeast1ms"], 3)
        self.assertEqual(contrasts["enabledVsUpstream"]["missesWith1msMoreGc"], 3)
        self.assertEqual(
            contrasts["enabledVsUpstream"]["validationThreadBytes"]["median"], 1
        )
        self.assertEqual(contrasts["enabledVsUpstream"]["byLayout"]["median"], MS)
        self.assertEqual(contrasts["repeatVsUpstream"]["passes"]["maximum"], 0)

    def test_diagnostic_timers_stay_out_of_primary(self):
        trace = dict(
            marks=[
                [1, "submit", 1],
                [2, "push", 1, 100, 9],
                [12, "changing", 1, 90, 9],
                [13, "extend", 1, 85, 9],
                [14, "valid", 1, 80, 9],
                [15, "done", 1],
            ],
            phases=[
                [3, 4, 1, "validate.tx"],
                [4, 6, 1, "validate.combine"],
                [7, 8, 1, "validate.ledger"],
            ],
            gc=[[5, 7]],
        )
        plan = [(1, [])]
        block = frames(trace, plan, "tx", True)[0]
        self.assertEqual(
            (block["wholeNs"], block["markedNs"], block["markedGcNs"]), (12, 3, 1)
        )
        for mode, instrumented in [
            ("tx", False),
            ("on", True),
            ("stake", True),
            ("off", True),
        ]:
            with self.assertRaises(ValueError):
                frames(trace, plan, mode, instrumented)
        with self.assertRaisesRegex(ValueError, "first late"):
            diagnostic([block | dict(forced=1)], trace["phases"], plan)
        with self.assertRaisesRegex(ValueError, "unexpected trace"):
            frames(trace | dict(marks=trace["marks"][:-1]), plan, "tx", True)


if __name__ == "__main__":
    unittest.main()
