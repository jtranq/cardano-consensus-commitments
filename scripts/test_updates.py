"""The comparison must detect disagreement at any intermediate block."""

import json
from pathlib import Path
import tempfile
import unittest

from updates import PASSES, ROOT, compare, workload


class TestComparison(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name)
        self.audit = [{"slot": "1", "utxoRoot": "a"}, {"slot": "2", "utxoRoot": "b"}]
        self.trace = self.src / "buffered.csv"
        self.trace.write_text("pass,slot,ns,utxoRoot\n" + "".join(
            f"{i},1,10,a\n{i},2,15,b\n" for i in range(1, PASSES+1)))
        initial = json.loads((ROOT / "results/index.json").read_text())
        self.log = self.src / "buffered.log"
        self.log.write_text(f'root={initial["root"]}\nentries={initial["entries"]}\n'
                            "file_bytes=20\nfile_bytes=40\n" + "".join(
                                f"allocated_bytes=50\nfinish_ns=8\nfile_bytes={40+3*i}\n"
                                for i in range(1, PASSES+1)))

    def test_includes_flush_and_excludes_warmup(self):
        result = compare(self.src, "buffered", self.audit, {})
        self.assertEqual(result["medianTotalNs"], 33)
        self.assertEqual(result["appendedBytes"], [3] * PASSES)

    def test_rejects_intermediate_mismatch(self):
        self.trace.write_text(self.trace.read_text().replace("3,1,10,a", "3,1,10,c"))
        with self.assertRaisesRegex(ValueError, "pass 3 at 1"):
            compare(self.src, "buffered", self.audit, {})

    def test_rejects_missing_sample(self):
        self.trace.write_text(self.trace.read_text().replace("3,2,15,b\n", ""))
        with self.assertRaisesRegex(ValueError, "incomplete"):
            compare(self.src, "buffered", self.audit, {})

    def test_rejects_missing_flush(self):
        self.log.write_text(self.log.read_text().replace("finish_ns=8\n", "", 1))
        with self.assertRaisesRegex(ValueError, "pass statistics"):
            compare(self.src, "buffered", self.audit, {})

    def test_rejects_unrecognized_input_before_decoding(self):
        with self.assertRaisesRegex(ValueError, "Unexpected trace"):
            workload(self.trace, self.audit)


if __name__ == "__main__":
    unittest.main()
