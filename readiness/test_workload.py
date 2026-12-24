"""Checks for the private network workload and trace analysis."""

from io import StringIO
import json
import unittest
import cbor2

from network_report import sync_comparison, timing
from readiness_report import percentile
from workload import padding
from testnet import next_adoption


class Measurement(unittest.TestCase):
    def test_missing_events(self):
        data = [{"end": "21"}, {"end": ""}, {"end": "309"}]
        result = timing(data, "end")
        self.assertEqual((result["observed"], result["missing"], result["p99Us"]), (2, 1, 309))
        self.assertEqual(percentile(range(1, 101), 0.99), 99)
        with self.assertRaises(ValueError):
            timing([{"end": ""}], "end")

    def test_wrong_catchup_tip(self):
        data = [
            dict(
                trial=0,
                mode=m,
                repeat=0,
                role=r,
                tip=m,
                stakeRoot=m,
                elapsedUs=10,
                peakRss=1,
                blocks=4,
            )
            for m in ("on", "off")
            for r in ("relay", "edge")
        ]
        self.assertEqual(sync_comparison(data, 1, 1)["edge"]["delta"]["medianTimePercent"], 0)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            sync_comparison(data[:-1], 1, 1)
        data[-1]["tip"] = "other"
        with self.assertRaisesRegex(ValueError, "disagreed"):
            sync_comparison(data, 1, 1)

    def test_partial_log(self):
        line = json.dumps({"data": {"kind": "TraceAdoptedBlock", "slot": 77}})
        log = StringIO(line)
        self.assertIsNone(next_adoption(log))
        self.assertEqual(log.tell(), 0)
        self.assertEqual(next_adoption(StringIO(line + "\n"))["slot"], 77)

    def test_sized_transfers(self):
        self.assertIsNone(padding(0))
        for n in (60, 128, 16384, 90112):
            tag = padding(n)
            self.assertEqual(tag.tag, 259)
            self.assertLessEqual(max(map(len, tag.value[0][0])), 64)
            self.assertLess(len(cbor2.dumps(tag)), 15000)


class RetainedHeaders(unittest.TestCase):
    def test_three_stores_must_agree(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from cluster import MAGIC, write
        from measure import combine, distribution, trie
        from audit_network import chain, ROLES

        snapshot = {"total": {"stakeSet": 1}, "pools": {"ab" * 28: {"stakeSet": 1}}}
        with TemporaryDirectory() as folder:
            root = Path(folder)
            write(root / "snapshots.json", {0: snapshot})
            expected = combine(MAGIC, 3, 0, trie([]), distribution(snapshot))
            body = [0, 3, None, 0, 0, 0, 4, 0, 0, 0, expected]

            def save(role, signature):
                disk = root / role / "db/volatile"
                disk.mkdir(parents=True, exist_ok=True)
                header = [body, signature]
                (disk / "blocks-0.dat").write_bytes(cbor2.dumps([7, [header, [], [], {}, []]]))
                return len(cbor2.dumps(header))

            for role in ROLES:
                width = save(role, b"a")
            samples = [dict(height=0, slot=3, epoch=0, txs=0, headerBytes=width, bodyBytes=4)]
            self.assertEqual(chain(root, samples, MAGIC, 100)["measuredBlocks"], 1)
            save("relay", b"b")
            with self.assertRaisesRegex(ValueError, "different measured"):
                chain(root, samples, MAGIC, 100)
            body[-1] = bytes(32)
            save("relay", b"a")
            with self.assertRaisesRegex(ValueError, "invalid commitment"):
                chain(root, samples, MAGIC, 100)
