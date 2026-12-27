"""Keep the first block and the startup work visible in live comparisons."""

from copy import deepcopy
import itertools
import unittest

from integrated import DEMAND, ORDER, PRIMED_ORDER
from primed_report import LIVE, clock_metrics


class PrimedTest(unittest.TestCase):
    def test_order(self):
        self.assertEqual(
            tuple(tuple(a for a in row if a != "previous") for row in PRIMED_ORDER),
            ORDER,
        )
        for row in PRIMED_ORDER:
            self.assertCountEqual(row, LIVE)
        for a, b in itertools.combinations(LIVE, 2):
            self.assertEqual(
                sum(row.index(a) < row.index(b) for row in PRIMED_ORDER), 3
            )

    @staticmethod
    def fixture():
        samples = [
            dict(
                slot=n + 8,
                txs=int(n > 0),
                forgeUs=[6000, 2000, 7000][n] if n < 3 else 500,
            )
            for n in range(DEMAND + 2)
        ]
        starts = [s["slot"] * 10_000 + 900 for s in samples]
        return samples, dict(
            setup=-400_000,
            ledgerOpen=-300_000,
            ledgerReady=-295_000,
            ready=-290_000,
            slotUs=10_000,
            stamps=[
                [t, t + s["forgeUs"]] for t, s in zip(starts, samples, strict=True)
            ],
        )

    def test_includes_first_forge_and_slot_delay(self):
        metrics = clock_metrics(*self.fixture())
        self.assertEqual(metrics["firstForgeMs"], 6)
        self.assertEqual(metrics["firstSlotToSnapshotMs"], 0.9)
        self.assertEqual(metrics["slotToForgeP99Ms"], 6.9)
        self.assertEqual(metrics["ledgerOpenMs"], 5)
        self.assertEqual(metrics["setupToDbOpenMs"], 110)

    def test_incomplete_or_inconsistent_clocks(self):
        samples, clock = self.fixture()
        for changed in (
            dict(slotUs=1000),
            dict(stamps=clock["stamps"][1:]),
            dict(stamps=clock["stamps"][:-1]),
            dict(ledgerReady=-1),
        ):
            with self.assertRaises(ValueError):
                clock_metrics(samples, clock | changed)
        altered = deepcopy(clock)
        altered["stamps"][0][1] += 1
        with self.assertRaises(ValueError):
            clock_metrics(samples, altered)
        with self.assertRaises(ValueError):
            clock_metrics(samples[1:], clock | dict(stamps=clock["stamps"][1:]))

    def test_restarts_require_the_same_snapshot_and_endpoint(self):
        from primed_restore import ORDER as restore_order, STAGES, check, h

        headers = [b"prefix", b"snapshot", b"suffix"]
        chain = dict(tip=h(headers[-1]).hex(), stakeRoot="expected")
        rows = []

        def counters(n):
            return dict(ticks=n, steal=0, swapKiB=0, pswpin=0, pswpout=0)

        for i, order in enumerate(restore_order):
            for arm in order:
                clock = dict(
                    zip(
                        STAGES,
                        (0, 5, 7, 10, 25 if arm == "enabled" else 15),
                        strict=True,
                    )
                )
                rows.append(
                    dict(
                        **chain,
                        index=i,
                        arm=arm,
                        snapshotTip=h(headers[1]).hex(),
                        before=counters(len(rows)),
                        after=counters(len(rows) + 1),
                        clock=clock,
                    )
                )
        result = check(rows, chain, headers)
        self.assertEqual(result["blocksAfterSnapshot"], 1)
        self.assertEqual(result["medianMs"], 0.010)
        for update in (
            dict(tip="different"),
            dict(stakeRoot="different"),
            dict(snapshotTip=h(headers[0]).hex()),
            dict(clock=rows[0]["clock"] | dict(OpenedDB=0)),
        ):
            with self.assertRaises(ValueError):
                check([rows[0] | update, *rows[1:]], chain, headers)

    def test_waits_for_snapshot_completion(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from primed_restore import snapshot_written

        with TemporaryDirectory() as folder:
            log = Path(folder) / "events.jsonl"
            log.write_text(
                '{"data":{"kind":"TookSnapshot","enclosedTime":{"edge":"Starting"}}}\n'
            )
            self.assertFalse(snapshot_written(log))
            with log.open("a") as stream:
                stream.write(
                    '{"data":{"kind":"TookSnapshot","enclosedTime":{"edge":0.2}}}\n'
                )
            self.assertTrue(snapshot_written(log))
