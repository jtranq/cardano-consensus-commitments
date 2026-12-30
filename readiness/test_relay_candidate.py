"""Checks for the full private node trial."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cbor2
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from candidate_network import DATA, dormant, probes, reject_wrong_answer, seed_outputs
from candidate_report import check_rejection, check_script, unpack, verify_fork
from long_sync import read_cbor
from cluster import read, write
from script_workload import ANSWER, spend
from workload import digest


class Candidate(unittest.TestCase):
    def test_genesis_growth_preserves_weights(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "shelley-genesis.json"
            funds = {"60" + "ab" * 28: 5000, "00" + "cd" * 56: 200}
            write(
                path,
                dict(
                    maxLovelaceSupply=7_000_000,
                    extraConfig=dict(initialFunds=dict(data=funds)),
                ),
            )
            write(root / "config.json", {})
            expected = seed_outputs(root, 5)
            actual = read(path)["extraConfig"]["initialFunds"]["data"]
            self.assertEqual(len(actual), 5)
            self.assertTrue(funds.items() <= actual.items())
            self.assertEqual(
                [actual[dormant(i).hex()] for i in range(3)], [2_000_000] * 3
            )
            self.assertEqual(
                probes(5, [200, 0]), [digest(dormant(i)).hex() + "#0" for i in range(3)]
            )
            self.assertEqual(expected, digest(path.read_bytes()).hex())
            with self.assertRaises(ValueError):
                seed_outputs(root, 6)

    def test_script_and_integrity_hash(self):
        key = Ed25519PrivateKey.generate()
        prev, collateral = bytes(32), b"x" * 32
        model = [1, 2, 3]
        tx = spend(key, prev, collateral, [{0: bytes(29), 1: 100_000_000}], model, 500)
        body, witness, txid, _ = unpack(tx.tx)
        self.assertEqual(txid, tx.txid)
        check_script(body, witness, model, collateral, ANSWER)
        for args in [
            (model, prev, ANSWER),
            (model, collateral, 0),
            ([2], collateral, ANSWER),
        ]:
            with self.assertRaises(ValueError):
                check_script(body, witness, *args)
        body[2] += 1
        with self.assertRaises(InvalidSignature):
            unpack(cbor2.dumps([body, witness, True, None]))

    def test_budget_error_is_not_script_rejection(self):
        class Peer:
            def exchange(self, *_):
                return [2, "PlutusV2 script failed: CekError overspending"]

        with self.assertRaisesRegex(ValueError, "expected script evaluation"):
            reject_wrong_answer(Peer(), type("Bad", (), {"tx": b"x"})())

    def test_wrong_root_must_differ_and_stay_unadopted(self):
        item = dict(
            error="InvalidCommitment",
            rejectedHeight=0,
            adopted=0,
            fields=11,
            expected="aa" * 32,
            supplied="bb" * 32,
        )
        check_rejection(item, False)
        for change in [
            dict(supplied=item["expected"]),
            dict(adopted=1),
            dict(fields=10),
        ]:
            with self.assertRaises(ValueError):
                check_rejection(item | change, False)

    def test_changed_fork_field_breaks_verification(self):
        directory = DATA / "candidate"
        live = read(directory / "live/run.json")
        folder = directory / "faults"
        archive = read_cbor(folder, "fork")
        header = cbor2.loads(archive["short"]["headers"][-1])
        header[0][10] = bytes(32)
        archive["short"]["headers"][-1] = cbor2.dumps(header)
        with patch("candidate_report.read_cbor", return_value=archive):
            with self.assertRaisesRegex(ValueError, "invalid signed fork"):
                verify_fork(folder, live)

    def test_fork_must_use_the_live_candidate(self):
        folder = DATA / "candidate"
        live = read(folder / "live/run.json")
        live["node"] = "00" * 32
        with self.assertRaisesRegex(ValueError, "different candidate"):
            verify_fork(folder / "faults", live)
