"""Check stream framing, timing attribution and failure handling."""

import unittest

import cbor2

from fetch_driver import sockets, transfer
from fetch_report import breakdown
from fetch_trace import FETCH, MUX, parse
from measure import h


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
