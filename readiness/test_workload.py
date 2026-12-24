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
