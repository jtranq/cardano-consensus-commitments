"""Check stream framing, timing attribution and failure handling."""

from datetime import datetime, timedelta, timezone
import unittest

import cbor2

from fetch_driver import sockets, transfer
from fetch_report import breakdown, check_recovery
from fetch_trace import FETCH, MUX, parse
from measure import h
from scheduled import sync_order
from wan_long_report import check_attempts


def segment(number, raw):
    return MUX.pack(1, number, len(raw)) + raw


class FetchTest(unittest.TestCase):
    def streams(self, header=cbor2.dumps([1, 2])):
        key = h(cbor2.dumps([1, 2]))
        request = segment(FETCH, cbor2.dumps([0, [1, key], [1, key]]))
        block = cbor2.CBORTag(24, b"\x82\x07\x85" + header + b"\x80\x80\xa0\x80")
        raw = cbor2.dumps([2]) + cbor2.dumps([4, block]) + cbor2.dumps([5])
        response = segment(FETCH | 32768, raw[:5]) + segment(2, b"abc")
        response += segment(FETCH | 32768, raw[5:])
        return [
            [(1000, request)],
            [(2000, response[:6]), (3000, response[6:-3]), (4000, response[-3:])],
        ], [key.hex()]

    def test_fragmented_headers_and_coalesced_messages(self):
        chunks, keys = self.streams()
        self.assertEqual(
            parse(chunks, keys, 0), dict(arrivals=[4], batches=[[0, 0, 1, 3, 4]])
        )

    def test_reject_changed_or_truncated_blocks(self):
        chunks, keys = self.streams(cbor2.dumps([1, 3]))
        with self.assertRaises(ValueError):
            parse(chunks, keys, 0)
        chunks, keys = self.streams()
        chunks[1].pop()
        with self.assertRaises(ValueError):
            parse(chunks, keys, 0)

    def test_only_one_bulk_socket(self):
        before = sockets("0 0 a:22 b:33\n\t cubic bytes_sent:300 bytes_retrans:50\n")
        after = sockets(
            "0 0 a:22 b:33\n\t cubic bytes_sent:10000300 bytes_retrans:100\n"
        )
        self.assertEqual(transfer(before, after), dict(sent=10000000, retransmitted=50))
        with self.assertRaises(ValueError):
            transfer(before | {"other": (1, 0)}, after | {"other": (10000000, 0)})
        with self.assertRaises(ValueError):
            transfer({}, after)

    def sample(self):
        return dict(
            batches=[[0, 0, 2, 4, 6], [1, 2, 3, 6, 23]],
            arrivals=[5, 7, 22],
            push=[6, 10, 23],
            gc=[[-3, 0], [7, 11], [18, 24]],
        )

    def test_pipelined_fetch_not_double_counted(self):
        result = breakdown(self.sample(), [9, 15, 25])
        self.assertEqual(result["peakOutstanding"], 2)
        self.assertEqual(result["beforeRequestUs"], 2)
        self.assertEqual(result["waitingUs"], 10)
        self.assertEqual(result["readyUs"], 13)
        self.assertEqual(result["gcReadyUs"], 6)
        self.assertEqual(result["gcUs"], 10)

    def test_missing_progress_is_unassigned(self):
        result = breakdown(self.sample(), [9, None, 25])
        self.assertEqual(result["unassignedUs"], 16)

    def test_wrong_range_or_impossible_sequence(self):
        for edit in (
            dict(push=[1, 10, 23]),
            dict(batches=[[1, 2, 3, 6, 23]]),
            dict(arrivals=[5, 22, 7]),
            dict(gc=[[2, 5], [3, 7]]),
        ):
            with self.assertRaises(ValueError):
                breakdown(self.sample() | edit, [9, 15, 25])


class RecoveryTest(unittest.TestCase):
    def fixture(self):
        order = list(sync_order())
        attempts, runs = [], []
        pending = range(15, len(order))
        delayed = [
            i for role in ("near", "far") for i in pending if order[i][1] == role
        ]
        for n, index in enumerate([*range(15), 15, 15, 15, 15, *delayed]):
            trial, role, mode = order[index]
            row = dict(trial=trial, role=role, mode=mode)
            t = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(minutes=5 * n)
            item = dict(row, index=index, launchUtc=t.isoformat())
            if n == 16:
                item.update(outcome="error", exitCode=1)
            elif 15 <= n < 19:
                item.update(outcome="timeout", timeoutSeconds=240)
            else:
                item.update(outcome="complete", elapsedUs=700000)
                runs.append(dict(row, elapsedUs=700000))
            attempts.append(item)
        return attempts, runs

    def test_paused_route_is_explicit(self):
        attempts, runs = self.fixture()
        for end in (24, 36):
            records = attempts[: end + 4]
            with self.assertRaises(ValueError):
                check_attempts(records, runs[:end])
            failed = check_attempts(records, runs[:end], recovery=True)
            self.assertEqual(failed, dict(far=[15] * 4, near=[]))
        for records in (attempts[:15] + attempts[19:], attempts[:21] + attempts[22:]):
            with self.assertRaises(ValueError):
                check_attempts(records, runs, recovery=True)

    def test_must_not_resume_on_failed_probe(self):
        info = dict(
            failedPeerSamples=[
                dict(utc="a", candidates=0, sent=20, retransmitted=0),
                dict(utc="b", candidates=10, sent=120, retransmitted=20),
            ],
            afterUK=[dict(bytes=8192, elapsedSeconds=8)],
        )
        self.assertEqual(check_recovery(info, 24)["sampledRetransmissionPct"], 20)
        with self.assertRaises(ValueError):
            check_recovery(info, 36)
        info["afterUK"].append(dict(bytes=1048576, elapsedSeconds=2))
        self.assertTrue(check_recovery(info, 36)["routeRecovered"])
