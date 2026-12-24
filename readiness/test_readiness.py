"""Checks for the replay and private network measurement code."""

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
import zlib

import cbor2
import zstandard

from archive import audit, blocks, first_chunk, INDEX, RECORD, h
from fixtures import fetch, ledger, MANIFEST, POINT, START
from readiness_report import (
    combine,
    MAGIC,
    POOL,
    read_pools,
    SAMPLE,
    verify_sample,
    ZERO,
)


class Inputs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)

    def test_pins(self):
        entries = [line.split() for line in MANIFEST.read_text().splitlines()]
        self.assertEqual(len(entries), len(set(p for _, p in entries)))
        paths = {p for _, p in entries if p.startswith("downloads/")}
        self.assertEqual(
            paths,
            {f"downloads/{i:05}.tar.zst" for i in range(first_chunk(640) - 4, first_chunk(670))},
        )
        self.assertTrue(all(len(bytes.fromhex(h)) == 32 for h, _ in entries))

    def test_cached_bytes_rechecked(self):
        p = self.work / "cached"
        p.write_bytes(b"abc")
        digest = sha256(b"abc").hexdigest()
        fetch("", p, digest)
        p.write_bytes(b"def")
        with self.assertRaisesRegex(ValueError, "wrong digest"):
            fetch("", p, digest)

    def test_checkpoint_layout(self):
        with (
            zstandard.open(self.work / "start.tar.zst", "wb") as raw,
            tarfile.open(fileobj=raw, mode="w|") as tar,
        ):
            for name in ("meta", "state", "tables/tvar", "../extra"):
                info = tarfile.TarInfo(POINT + "/" + name)
                info.size = len(name)
                tar.addfile(info, BytesIO(name.encode()))
        ledger(self.work)
        db = self.work / "full/db/ledger" / str(START)
        self.assertEqual(
            {f.name: f.read_text() for f in db.iterdir()},
            {"meta": "meta", "state": "state", "tables": "tables/tvar"},
        )
        self.assertFalse((db.parent / "extra").exists())

    def test_cross_epoch_continuity(self):
        for e in (640, 641):
            meta = dict(epoch=e, first=e, last=e, blocks=1, ancestor=str(e - 1), tip=str(e))
            path = self.work / f"trace/{e}/audit.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(meta))
        self.assertEqual(len(audit(self.work, 640, 642)), 2)
        meta["ancestor"] = "other"
        path.write_text(json.dumps(meta))
        with self.assertRaisesRegex(ValueError, "chain discontinuity"):
            audit(self.work, 640, 642)

    def test_body_and_index(self):
        # The input uses an indefinite array. Hash the exact body bytes.
        parts = [b"\x9f\xa0\xff", b"\x80", b"\xa0", b"\x80"]
        data = b"".join(parts)
        body = [0, 123, None, 0, 0, 0, len(data), h(b"".join(map(h, parts))), 0, 0]
        header = cbor2.dumps([body, b"fixture"])
        raw = b"\x82\x07\x85" + header + data

        def index(payload):
            return INDEX.pack(0, 3, len(header), zlib.crc32(payload), h(header), 123)

        self.assertEqual(next(blocks(raw, index(raw), 0))[2], [h(b"\xa0")])
        modified = raw[:-1] + b"\xa0"
        with self.assertRaisesRegex(ValueError, "invalid indexed"):
            next(blocks(modified, index(raw), 0))
        with self.assertRaisesRegex(ValueError, "body hash"):
            next(blocks(modified, index(modified), 0))


class Commitments(unittest.TestCase):
    def test_invalid_and_zero_pool_rows(self):
        def dist(records):
            raw = RECORD.pack(640, 1, len(records)) + b"".join(POOL.pack(*p) for p in records)
            return read_pools(BytesIO(raw), 640, 1)

        a, b = (bytes(28), 0), (b"x" * 28, 1)
        self.assertNotEqual(dist([a, b])[1], dist([b])[1])
        for bad in ([b, a], [a, a, b], [a]):
            with self.assertRaises(ValueError):
                dist(bad)

    def test_samples(self):
        tx, stake = h(b"tx"), h(b"stake")
        root = combine(MAGIC, 1, 640, tx, stake)
        encoded = SAMPLE.pack(1, 640, 82, tx, stake, root)
        self.assertEqual(verify_sample(encoded, 1, 640, tx, stake, True), (82, root))
        for offset in (7, 15, 24, 56, 88):
            changed = bytearray(encoded)
            changed[offset] ^= 1
            with self.assertRaises(ValueError):
                verify_sample(changed, 1, 640, tx, stake, True)
        blank = SAMPLE.pack(1, 640, 42, ZERO, ZERO, ZERO)
        self.assertEqual(verify_sample(blank, 1, 640, tx, stake, False), (42, ZERO))
        with self.assertRaises(ValueError):
            verify_sample(encoded, 1, 640, tx, stake, False)
