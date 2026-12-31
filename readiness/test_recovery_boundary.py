import unittest

from recovery_boundary import DATA, SIZES, check, read_cbor, timings


class BoundaryChecks(unittest.TestCase):
    def test_reject_missing_prefix_and_reordered_samples(self):
        records = [[1, n, 16 * n if n < 180 else 0, 10, 2] for n in reversed(SIZES)]
        self.assertEqual(timings(records, 1)["179"]["candidate"]["medianNs"], 2)
        with self.assertRaisesRegex(ValueError, "reordered"):
            timings(records[::-1], 1)
        records[1][2] = 0
        with self.assertRaisesRegex(ValueError, "prefix"):
            timings(records, 1)

    def test_reject_extra_fixture_files(self):
        public = read_cbor(DATA / "preparation", "boundary")
        with self.assertRaisesRegex(ValueError, "unexpected boundary files"):
            check(dict(public, extra=b""))
