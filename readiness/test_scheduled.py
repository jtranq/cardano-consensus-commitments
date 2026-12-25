"""Controls and evidence checks for the fixed Conway schedule."""

from collections import Counter
from copy import deepcopy
from itertools import permutations
import unittest

import cbor2

from scheduled import COUNT, EPOCH, FIELDS, STEP, order, sync_order, samples
from scheduled_report import check_chain, compare
from testnet import MAGIC, header_fields
from measure import distribution, h


class Schedule(unittest.TestCase):
    def test_balanced_positions_and_predecessors(self):
        design = list(order())
        self.assertEqual(len(design), 10)
        modes = {"off", "repeat", "tx", "stake", "on"}
        for column in zip(*design, strict=True):
            self.assertEqual(Counter(column), {m: 2 for m in modes})
        edges = Counter((a, b) for row in design for a, b in zip(row, row[1:]))
        self.assertEqual(edges, {e: 2 for e in permutations(modes, 2)})
        for role in ("near", "far"):
            rows = [
                [
                    name
                    for trial, path, name in sync_order()
                    if (trial, path) == (i, role)
                ]
                for i in range(6)
            ]
            self.assertEqual(
                set(map(tuple, rows)), set(permutations(("off", "repeat", "on")))
            )

    def test_residency_samples_separate_from_timings(self):
        def sample(live=0, slot=0):
            item = dict.fromkeys(FIELDS, 0)
            item.update(slot=slot, liveBytes=live, forgeNs=1, adoptionNs=2)
            return "scheduled," + ",".join(map(str, item.values()))

        self.assertEqual(len(samples(sample(), [[]], False)), 1)
        self.assertEqual(len(samples(sample(1), [[]], True)), 1)
        with self.assertRaisesRegex(ValueError, "schedule"):
            samples(sample(slot=1), [[]], False)
        with self.assertRaisesRegex(ValueError, "residency"):
            samples(sample(1), [[]], False)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            samples("", [[]], False)

    def test_compare_within_round_before_taking_median(self):
        g = [
            {
                "off": {"forgeNs": x, "peakRss": x},
                "repeat": {"forgeNs": y, "peakRss": y},
            }
            for x, y in [(10, 20), (100, 105), (120, 121)]
        ]
        result = compare(g)["ranges"]["repeat"]
        self.assertEqual(result["forgeNs"]["median"], 5)
        self.assertEqual(result["peakRss"]["median"], 5)

    def test_fixed_signed_fields(self):
        key = b"k" * 28
        weights = {e: {key: 1 + (100_000_000 if e >= 2 else 0)} for e in range(4)}
        roots = {
            e: distribution(
                dict(
                    total={"stakeSet": p[key]}, pools={key.hex(): {"stakeSet": p[key]}}
                )
            )
            for e, p in weights.items()
        }
        ids = [[], [bytes(32)]] + [[] for _ in range(COUNT - 2)]
        record = dict(magic=MAGIC, weights=weights, headers=[])
        parent = None
        for i, batch in enumerate(ids):
            slot = i * STEP
            epoch = slot // EPOCH
            body = [i, slot, parent, None, None, None, 1, bytes(32), None, None]
            body += header_fields(MAGIC, slot, epoch, batch, roots[epoch])
            raw = cbor2.dumps([body, b"fixture"])
            parent = h(raw)
            record["headers"].append(raw)
        _, result = check_chain(record, ids, MAGIC)
        self.assertEqual(result["tip"], parent.hex())
        for index, value in [(1, 42), (2, bytes(32)), (10, bytes(32))]:
            bad = deepcopy(record)
            body, signature = cbor2.loads(bad["headers"][0])
            body[index] = value
            bad["headers"][0] = cbor2.dumps([body, signature])
            with self.assertRaises(ValueError):
                check_chain(bad, ids, MAGIC)

    def test_direct_heap_cost_counts_one_sample_at_a_time(self):
        from scheduled_report import heap_samples

        def profile(a, b):
            return f"BEGIN_SAMPLE 1\nX.Commitment.Cache\t{a}\nARR_WORDS\t{b}\nEND_SAMPLE 1\n"

        stats = heap_samples(profile(20, 10) + profile(10, 95))
        self.assertEqual(stats["maxDirectBytes"], 20)
        self.assertEqual(stats["sampledPeakBytes"], 105)
        with self.assertRaisesRegex(ValueError, "partial"):
            heap_samples(profile(20, 10) + "BEGIN_SAMPLE 2")

    def test_pair_validation_by_slot_and_check_bounds(self):
        from scheduled_validation import validated

        samples = [dict(slot=0, adoptionNs=10), dict(slot=42, adoptionNs=8)]
        text = "validated,0,7\nvalidated,42,6"
        self.assertEqual([r["validationNs"] for r in validated(text, samples)], [7, 6])
        for invalid in (
            text + "\nvalidated,84,1",
            text.splitlines()[0],
            text.replace("42", "0"),
            text.replace("42,6", "42,9"),
        ):
            with self.assertRaises(ValueError):
                list(validated(invalid, samples))
