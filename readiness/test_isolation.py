"""Regressions for the private network controls and diagnostic event decoder."""

import struct
import unittest

from phases import events, intervals
from isolation_report import profile
from partial_epoch import check
from testnet import CONTROL, MAGIC, STAKE_ONLY, TX_ONLY, combine, header_fields, trie


class IsolationTests(unittest.TestCase):
    def test_mode_binds_only_selected_inputs(self):
        ids, stake = [bytes([1]) * 32], bytes([2]) * 32
        zero = bytes(32)
        for magic, tx, pools in (
            (MAGIC, trie(ids), stake),
            (TX_ONLY, trie(ids), zero),
            (STAKE_ONLY, zero, stake),
        ):
            fields = header_fields(magic, 5, 1, ids, stake)
            self.assertEqual(fields, [combine(magic, 5, 1, tx, pools)])
            self.assertNotEqual(fields, header_fields(magic, 6, 1, ids, stake))
            self.assertEqual(fields == header_fields(magic, 5, 1, [], stake), magic == STAKE_ONLY)
            self.assertEqual(fields == header_fields(magic, 5, 1, ids, zero), magic == TX_ONLY)
        self.assertEqual(header_fields(CONTROL, 5, 1, ids, stake), [])
        with self.assertRaises(ValueError):
            header_fields(764824073, 5, 1, ids, stake)

    def test_rts_variable_record(self):
        def user(ns, label):
            return struct.pack(">HQH", 19, ns, len(label)) + label

        header = b"hdrbhetbetb\0" + struct.pack(">HHII", 19, 65535, 0, 0) + b"ete\0hetehdredatb"
        raw = header + user(28, b"cc end forge.hit 71") + user(12, b"cc begin forge.hit 71")
        raw += user(10, b"unrelated") + struct.pack(">H", 65535)
        self.assertEqual(list(intervals(events(raw))), [("forge.hit", 71, 12, 28)])
        for damaged in [b"", raw[:-1], raw + b"x", raw[:32]]:
            with self.assertRaises(ValueError):
                list(events(damaged))

    def test_short_epoch_requires_miss_in_both_paths(self):
        events = [(slot, op + ".miss", 1, 2) for op in ("forge", "validate") for slot in (4, 31)]
        check(events, [4, 31])
        for wrong in [events[:-1], events + [(10, "prepare.complete", 1, 2)]]:
            with self.assertRaises(ValueError):
                check(wrong, [4, 31])

    def test_incomplete_profile(self):
        resource = dict(
            mode="off",
            role="relay",
            gcWindows=1,
            gcNs=20,
            stakeHits=0,
            stakeMisses=0,
            prepared=0,
            partial=0,
            allocatedBytes=123,
        )
        samples = [dict(slot=n, epoch=0) for n in [4, 11]]
        data = dict(
            spans=[[4, "validate.ledger", 0, 40], [11, "validate.ledger", 30, 55]], gc=[[10, 30]]
        )
        stats = profile(data, samples, resource)
        self.assertEqual(stats["phases"]["validate.ledger"]["gcOverlap"], 1)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            profile(data, samples, dict(resource, mode="tx"))
        with self.assertRaisesRegex(ValueError, "missing ledger"):
            profile(dict(data, spans=data["spans"][:1]), samples, resource)

    def test_validation_percentile_uses_per_block_sums(self):
        resource = dict(
            mode="on",
            role="relay",
            gcWindows=0,
            gcNs=0,
            stakeHits=1,
            stakeMisses=1,
            partial=1,
            prepared=1,
            allocatedBytes=120,
        )
        samples = [dict(slot=1, epoch=0), dict(slot=8, epoch=1)]
        spans = [
            [1, "validate.ledger", 0, 300],
            [1, "validate.tx", 301, 303],
            [1, "validate.miss", 304, 400],
            [1, "validate.combine", 401, 405],
            [1, "prepare.complete", 410, 417],
            [8, "validate.ledger", 500, 900],
            [8, "validate.tx", 901, 910],
            [8, "validate.hit", 911, 912],
            [8, "validate.combine", 913, 918],
            [8, "prepare.partial", 919, 927],
        ]
        raw = dict(spans=spans, gc=[])
        stats = profile(raw, samples, resource)
        self.assertEqual(stats["markedValidationP99Ns"], 109)
        self.assertEqual(stats["firstBlockCacheMissEpochs"], [0])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            profile(raw, samples * 2, resource)

    def test_unmatched_phase_is_not_a_sample(self):
        start, end = (1, "validate.miss", 19, "begin"), (2, "validate.miss", 19, "end")
        for bad in [[start], [end], [start, start, end], [end, end], [start, (*end[:3], "x")]]:
            with self.assertRaises(ValueError):
                list(intervals(bad))
