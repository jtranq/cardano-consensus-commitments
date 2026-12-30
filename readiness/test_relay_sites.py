import copy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cbor2

from candidate_network import DATA, probes, seed_outputs
from cluster import read, write
from long_sync import read_cbor
from measure import h
from sites_report import (
    check_rotation,
    endpoints,
    fork_weights,
    no_swap,
    outage,
    rejection,
    site,
)


class Sites(unittest.TestCase):
    def test_initial_funds_file_has_identical_allocations(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            genesis = root / "shelley-genesis.json"
            template = read_cbor(DATA / "candidate/live", "genesis")
            count = len(template["extraConfig"]["initialFunds"]["data"]) + 5
            write(root / "config.json", {})
            write(genesis, template)
            seed_outputs(root, count)
            allocations = read(genesis)["extraConfig"]["initialFunds"]["data"]
            write(genesis, template)
            digest = seed_outputs(root, count, stream=True)
            ref = read(genesis)["extraConfig"]["initialFunds"]
            payload = root / "funds.json"
            self.assertEqual(
                ref, dict(file=[payload.name], hash=h(payload.read_bytes()).hex())
            )
            self.assertEqual(allocations, read(payload))
            self.assertEqual(digest, h(genesis.read_bytes()).hex())

    def test_rotation_rejects_redistribution_with_unchanged_total(self):
        folder = DATA / "candidate/live"
        genesis, chain = (read_cbor(folder, k) for k in ("genesis", "chain"))
        check_rotation(genesis, chain)
        active = chain["active"][2]
        a, b = [k for k in active if active[k] > 1][:2]
        active[a] -= 1
        active[b] += 1
        with self.assertRaisesRegex(ValueError, "epoch-two pool weights"):
            check_rotation(genesis, chain)

    def test_rejection_must_name_the_signed_header(self):
        directory = DATA / "sites/faults"
        records = read(directory / "faults.json")
        for mode in ("wrong", "missing"):
            event = read_cbor(directory, mode + "-rejection")
            genesis = read_cbor(directory, mode)
            event["event"]["block"]["hash"] = "ff" * 32
            with patch("sites_report.read_cbor", side_effect=[event, genesis]):
                with self.assertRaisesRegex(ValueError, "invalid rejection evidence"):
                    rejection(directory, mode, records[mode])

    def test_fork_weights(self):
        fork_weights(DATA / "candidate/faults")

    def test_swap(self):
        counters = dict(swapKiB=0, ticks=1, pswpin=1, pswpout=2)
        record = dict(before=counters, after=dict(counters, ticks=2))
        no_swap(record)
        for key in ("swapKiB", "pswpin", "pswpout"):
            with self.assertRaises(ValueError):
                no_swap(dict(record, after={**record["after"], key: 3}))

    def test_outage_requires_progress_while_disconnected(self):
        points = [dict(block=i, hash=str(i)) for i in range(1001)]
        good = dict(
            before=830, start=points[850], end=points[914], after=1000, snapshot=True
        )
        self.assertEqual(outage(good, points, 1000), 64)
        for delta in (
            dict(end=points[913]),
            dict(snapshot=False),
            dict(start=dict(points[850], hash="wrong")),
            dict(after=999),
        ):
            with self.assertRaises(ValueError):
                outage(good | delta, points, 1000)

    def test_check_every_site_against_same_chain(self):
        folder = DATA / "candidate/live"
        data = read_cbor(folder, "chain")
        data["tail"] = []
        live = read(folder / "run.json")
        epoch = max(data["active"])
        n = len(data["headers"])
        live.update(
            anchor=dict(
                block=n - 1, hash=live["chain"]["tip"], slot=data["samples"][-1]["slot"]
            )
        )
        points = endpoints(live, data)
        record = copy.deepcopy(live)
        stake = record["chain"].pop("stakeRoots")[str(epoch)]
        record["chain"].pop("activeStake")
        markers = probes(live["genesisOutputs"], read(DATA / "weights.json"))
        counters = dict(swapKiB=0, ticks=1, pswpin=0, pswpout=0)
        record.update(
            role="relay",
            markers=dict.fromkeys(markers, 2_000_000),
            before=counters,
            after=dict(counters, ticks=2),
            boots=[dict(peakKiB=1, socketSeconds=1)],
            latencyUs=[1] * n,
            probes=[dict(minRttUs=1, medianRttUs=2)] * 2,
            observedEpoch=epoch,
            observedStake=stake,
            height=n - 1,
            tip=points[-1]["hash"],
        )
        self.assertEqual(site("relay", record, live, points)["timedBlocks"], n)
        for delta in (
            dict(node="wrong"),
            dict(observedStake="wrong"),
            dict(chain=dict(record["chain"], tip="wrong")),
            dict(height=n - 2),
            dict(markers={}),
            dict(latencyUs=[]),
            dict(probes=[]),
        ):
            with self.assertRaises(ValueError):
                site("relay", record | delta, live, points)
        data["tail"] = [cbor2.dumps(cbor2.loads(data["headers"][-1]))]
        with self.assertRaisesRegex(ValueError, "trailing header"):
            endpoints(live, data)
