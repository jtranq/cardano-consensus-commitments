from collections import Counter
from itertools import pairwise
import json
import unittest
from unittest.mock import patch

import window_trial as trial
from window_inputs import normalized, payments


class RollbackLimit(unittest.TestCase):
    def test_design_balances_order_and_carryover(self):
        runs = list(trial.order())
        self.assertEqual(len(runs), 64)
        for meter in trial.METERS:
            first = [k for m, _, k, _ in runs if m == meter][::8]
            self.assertEqual(first, [400, 700, 400, 700])
            for limit in trial.LIMITS:
                arms = [arm for m, _, k, arm in runs if m == meter and k == limit]
                orders = [arms[i : i + 4] for i in range(0, 16, 4)]
                for position in zip(*orders):
                    self.assertCountEqual(position, trial.PRIMARY)
                pairs = Counter(p for row in orders for p in pairwise(row))
                self.assertEqual(len(pairs), 12)
                self.assertEqual(set(pairs.values()), {1})

    def test_retained_plutus_bodies(self):
        _, plan = payments()
        self.assertEqual(len(plan), 1026)
        self.assertEqual(sum(len(batch) for _, batch in plan), 8919)

    def test_only_limit_and_required_hashes_may_change(self):
        def config(k, epoch=14000):
            return normalized(
                {
                    "config.json": json.dumps(
                        dict(ByronGenesisHash=k, ShelleyGenesisHash=k)
                    ),
                    "shelley-genesis.json": json.dumps(
                        dict(securityParam=k, epochLength=epoch)
                    ),
                    "byron-genesis.json": json.dumps(dict(protocolConsts=dict(k=k))),
                }
            )

        self.assertEqual(config(400), config(700))
        self.assertNotEqual(config(400), config(700, epoch=7000))

    def test_step_has_fixed_windows_and_pairs_by_body(self):
        base = [dict(wholeNs=(i + 1) ** 2) for i in range(1026)]
        change = [
            dict(wholeNs=r["wholeNs"] * (2 if 400 <= i < 500 else 1))
            for i, r in enumerate(base)
        ]
        self.assertEqual(trial.step(change, base, 400), 100)
        self.assertEqual(trial.step(base, change, 400), -50)
        self.assertEqual(trial.step(base, change, 700), 0)

    def trace(self):
        marks, phases = [], []
        for i in range(3):
            t = 100 * i
            marks.extend(
                [
                    [t, "submit", i],
                    [t + 1, "cpuStart", 10 * t],
                    [t + 2, "push", i, 100, 8],
                    [t + 12, "changing", i, 80, 8],
                    [t + 15, "extend", i, 75, 8],
                    [t + 16, "cpuEnd", 10 * t + 10],
                    [t + 17, "valid", i, 50, 8],
                    [t + 18, "done", i],
                ]
            )
            phases.extend([[t + 4, t + 6, i, "compare"], [t + 7, t + 10, i, "prepare"]])
        marks.append([219, "copy", 0])
        return dict(marks=marks, gc=[[5, 8]], phases=phases)

    @patch.object(trial, "BLOCKS", 3)
    def test_diagnostic_spans_and_first_immutable_copy(self):
        rows, db = trial.frames(self.trace(), 2, True, True)
        self.assertEqual(db["firstCopy"], 2)
        self.assertEqual(rows[0]["gcNs"], 3)
        self.assertEqual(rows[1]["cpuNs"], 10)
        self.assertEqual(rows[2]["combinedNs"], 5)
        self.assertEqual(rows[0]["wholeNs"], 15)
        stats = trial.describe(rows)
        self.assertEqual(stats["p99Ms"]["combined"], 0.000005)
        self.assertEqual(stats["tail"][0]["slot"], 0)

    @patch.object(trial, "BLOCKS", 3)
    def test_reject_wrong_arm_and_bad_instrumentation(self):
        for diagnostic, candidate in [(False, True), (True, False)]:
            with self.assertRaises(ValueError):
                trial.frames(self.trace(), 2, diagnostic, candidate)
        trace = self.trace()
        trace["phases"].pop()
        with self.assertRaisesRegex(ValueError, "incomplete"):
            trial.frames(trace, 2, True, True)
        for group, i, field, value in (
            ("phases", 1, 1, 99),  # ends after validation
            ("marks", 1, 2, 999),  # negative process CPU consumption
            ("marks", -1, 0, 119),  # copy before k
            ("marks", -1, 2, 1),  # skipped an immutable block
        ):
            trace = self.trace()
            trace[group][i][field] = value
            with self.subTest(event=trace[group][i]), self.assertRaises(ValueError):
                trial.frames(trace, 2, True, True)
