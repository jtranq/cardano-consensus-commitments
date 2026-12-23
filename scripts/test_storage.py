"""Consistency checks for recovery and the independent UTxO replay."""
import tempfile
import unittest
from pathlib import Path

from buckets import histogram
from check_roots import WIDTH, apply
from storage import checkpoints, check_points, check_rows
from verify import digest


class StorageChecks(unittest.TestCase):
    def test_cross_bucket_changes(self):
        left = bytes(34)
        right = bytes([255])*34
        data = b"\x81\xbf\x58\x22" + left + b"\x41a\x58\x22" + right + b"\x41b\xff"
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "tables"
            fixture.write_bytes(data)
            bodies = [b""] * WIDTH
            _, root = histogram(fixture, bodies)
        self.assertEqual(bodies[0], left + digest(7, b"a"))
        self.assertEqual(bodies[-1], right + digest(7, b"b"))
        hashes = [None] * WIDTH + [digest(8, b) for b in bodies]
        for i in range(WIDTH-1, 0, -1):
            hashes[i] = digest(9, hashes[2*i], hashes[2*i+1])
        self.assertEqual(root, hashes[1].hex())
        with self.assertRaisesRegex(ValueError, "duplicate"):
            apply(bodies, hashes, [(left, b"c")])
        apply(bodies, hashes, [(left, b""), (right, b"")])
        self.assertEqual(apply(bodies, hashes, [(right, b"b"), (left, b"a")]), root)

    def test_interrupted_sequence(self):
        rows = [{"slot": "1", "utxoRoot": "a"}, {"slot": "2", "utxoRoot": "b"}]
        points = checkpoints("checkpoint,1,A,a,1,33554432,4,6,7,8,False,15\n"
                             "checkpoint,2,B,b,1,1,2,3,4,5,True,10")
        check_points(points, rows)
        with self.assertRaisesRegex(ValueError, "missing final"):
            check_points(points[:1], rows)
        with self.assertRaisesRegex(ValueError, "root or slot"):
            check_points(points[::-1], rows)
        with self.assertRaisesRegex(ValueError, "different block counts"):
            check_rows(rows[:1], rows, ["slot"])
        with self.assertRaisesRegex(ValueError, "utxoRoot differs"):
            check_rows(rows[::-1], rows, ["utxoRoot"])
        points[0]["pendingBytes"] -= 1
        with self.assertRaisesRegex(ValueError, "premature"):
            check_points(points, rows)


if __name__ == "__main__":
    unittest.main()
