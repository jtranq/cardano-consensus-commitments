"""Cross-language reference vectors and replay integrity checks."""

import csv
import gzip
import json
from pathlib import Path
import tempfile
import unittest

from pair_input import combine, h, nibbles, trie
from pair_report import checked_times, read_ledger
from vectors import u64


class PairTests(unittest.TestCase):
    def test_trie(self):
        ids = [h(u64(i)) for i in range(257)]
        for n, root in [
            (0, "45b0cfc220ceec5b7c1c62c4d4193d38e4eba48e8815729ce75f9c0ab0e4c1c0"),
            (1, "49d752d26f3598aad03cc384fe36f4a5c9114976b862f9a735858362c5e104aa"),
            (24, "e73a8a8914c968811c77f667c75a6dfc8206b57896407151b334eb24133eb058"),
            (25, "43c174949a2c26ebd912b9e3c3ee743a57d15eb0ce172de59b8bfe9716edef50"),
            (256, "0b20ea663a79208e5acc1a0aa2952e11287c0c7316aba4871c9891cd72a3ac8d"),
            (257, "e99d7b22e1666c1e6f399821bdfca701df43a649492eee68ae1178f684319412"),
        ]:
            self.assertEqual(trie(ids[:n]).hex(), root)
        self.assertEqual(nibbles(256), bytes([1, 9, 0, 1, 0, 0]))
        self.assertNotEqual(trie(ids), trie(ids[::-1]))

    def test_context(self):
        fields = [1, 2, 3, bytes(32), bytes(range(32))]
        root = combine(*fields)
        for i in range(5):
            changed = fields.copy()
            changed[i] = 4 if i < 3 else h(fields[i])
            self.assertNotEqual(root, combine(*changed))

    def test_checked_trace(self):
        row = dict(slot="12", epoch="1", root="r", txRoot="t", stakeRoot="s", ns="40")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "trace.csv"
            with path.open("w") as f:
                writer = csv.DictWriter(f, fieldnames=row)
                writer.writeheader()
                writer.writerow(row)
            self.assertEqual(checked_times(path, [row], "Both", True), [40])
            for key in ["slot", "epoch", "root", "txRoot", "stakeRoot"]:
                with self.assertRaises(ValueError):
                    checked_times(path, [{**row, key: "wrong"}], "Both", True)
            for ref in ([], [row, row]):
                with self.assertRaises(ValueError):
                    checked_times(path, ref, "Both", True)

    def test_ledger_workload(self):
        ref = [{"slot": "12", "transactions": "3"}]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "ledger.csv"
            path.write_text("slot\ttotalTime\tgc\tblockBytes\tstats\n12\t2\t1\t100\t3\n")
            self.assertEqual(read_ledger(path, ref), ([2], [1], [100]))
            with self.assertRaises(ValueError):
                read_ledger(path, [{"slot": "12", "transactions": "2"}])


class PublishedPairTests(unittest.TestCase):
    def test_published_totals_and_roots(self):
        directory = Path(__file__).resolve().parents[1] / "results" / "pair"
        result = json.loads((directory / "summary.json").read_text())
        with gzip.open(directory / "timings.csv.gz", "rt") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 51770)
        self.assertEqual(sum(int(r["transactions"]) for r in rows), 297109)
        self.assertEqual(sum(int(r["blockBytes"]) for r in rows), 351308890)
        self.assertEqual(result["proofs"]["tx"]["count"], result["transactions"])
        self.assertEqual(result["proofs"]["pool"]["count"], sum(v["pools"] for v in result["epochs"].values()))
        for mode, run in result["validated"].items():
            self.assertEqual(sum(int(r[mode + "LedgerUs"]) for r in rows), run["ledgerUs"]["sum"])
            self.assertEqual(sum(int(r.get(mode + "Ns", 0)) for r in rows), run["hookNs"]["sum"])
        for row in result["examples"]:
            self.assertEqual(row["stakeRoot"], result["epochs"][row["epoch"]]["root"])
            root = combine(764824073, int(row["slot"]), int(row["epoch"]),
                           bytes.fromhex(row["txRoot"]), bytes.fromhex(row["stakeRoot"]))
            self.assertEqual(root.hex(), row["root"])
