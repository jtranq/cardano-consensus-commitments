"""Guard workload reconstruction and within-round peer timing comparisons."""

from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

import cbor2

from long_sync import BLOCKS, PATHS, progress
from long_sync_report import checked, collection, contrasts, payment_block, windows
from measure import h


class LongSync(unittest.TestCase):
    def test_conway_body_containers(self):
        for count in (0, 23, 24, 255):
            encoded = collection(128, [b"\x01"] * count)
            self.assertEqual(cbor2.loads(encoded), [1] * count)
            self.assertEqual(encoded[0], 128 + count if count <= 23 else 159)
        self.assertEqual(collection(160, [b"\x00\x01"] * 24)[:1], b"\xbf")

    def test_exact_transaction_bytes(self):
        # A non-minimal integer makes accidental re-encoding detectable.
        raw = bytes.fromhex("84a1001801a0f5f6")
        ids, (size, digest) = payment_block([raw])
        self.assertEqual(ids, [h(raw[1:5])])
        parts = [b"\x81" + raw[1:5], b"\x81\xa0", b"\xa0", b"\x80"]
        self.assertEqual(size, sum(map(len, parts)))
        self.assertEqual(digest, h(b"".join(map(h, parts))))
        changed = raw[:-1] + b"\xa0"
        self.assertEqual(payment_block([changed])[0], ids)
        self.assertNotEqual(payment_block([changed])[1][1], digest)

    def test_progress_matches_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "events"
            log.write_text(
                '{"at":"1970-01-01T00:00:01.001000Z","data":{"kind":"ValidCandidate","block":"ab@42"}}\n'
            )
            self.assertEqual(progress(log, ["cd", "ab"], 10**9), [None, 1000])
            with self.assertRaisesRegex(ValueError, "unknown"):
                progress(log, ["cd"], 10**9)

    def test_corrupted_checkpoints(self):
        times = list(range(1, BLOCKS + 1))
        self.assertEqual(windows(times, BLOCKS)["after1026"], BLOCKS - 1026)
        for index, val in ((1025, None), (4097, None), (50, 49), (-1, BLOCKS + 1)):
            bad = times.copy()
            bad[index] = val
            with self.assertRaises(ValueError):
                windows(bad, BLOCKS)

    def test_paired_before_median(self):
        results = contrasts(
            [
                dict(off=100, repeat=102, on=101),
                dict(off=20, repeat=19, on=25),
                dict(off=10, repeat=11, on=11),
            ]
        )
        self.assertEqual(results["combined"]["median"], 10)
        self.assertEqual(results["medianAbsBaselinePct"], 5)
        self.assertEqual(results["paired"][0]["bothControls"], 0)

    def test_reject_wrong_peer_or_network(self):
        chain = dict(tip="a", stakeRoot="b")
        link = dict(
            targetRttMs=PATHS["far"][0],
            oneWayJitterMs=PATHS["far"][1],
            mbps=100,
            bytes=10,
            writes=4,
            maxLateMs=0,
        )
        record = dict(
            **chain,
            trial=1,
            role="far",
            mode="on",
            link=link,
            elapsedUs=BLOCKS,
            peakRss=10,
            swapIn=0,
            swapOut=0,
        )
        trial = (1, "far", "on")
        times = list(range(1, BLOCKS + 1))
        checked(trial, record, chain, times)
        for key, value in (
            ("trial", 2),
            ("tip", "x"),
            ("stakeRoot", "x"),
            ("mode", "repeat"),
            ("link", {**link, "mbps": 1}),
        ):
            bad = deepcopy(record)
            bad[key] = value
            with self.assertRaises(ValueError):
                checked(trial, bad, chain, times)

    def test_show_every_round(self):
        from xml.etree import ElementTree
        from sync_plot import plot

        group = contrasts([dict(off=100, repeat=103, on=98)] * 6)
        link = dict.fromkeys(("1026", "4098", "8194"), group)
        svg = ElementTree.fromstring(plot(dict(near=link, far=link)))
        points = svg.findall(".//{http://www.w3.org/2000/svg}circle")
        self.assertEqual(len(points), 2 * 3 * 2 * 6 + 2)

    def test_published_measurements(self):
        from long_sync_report import measurements, read

        folder = Path(__file__).resolve().parents[1] / "results/readiness/long-sync"
        saved = read(folder / "summary.json")
        stats = measurements(folder, saved["chains"])
        self.assertEqual(stats, {k: saved[k] for k in stats})
        self.assertEqual(stats["peers"], 36)
        self.assertEqual(stats["missingEvents"], 0)
