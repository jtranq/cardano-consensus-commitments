"""Verify compressed public load records against the original mixed-node experiment."""

import argparse
from base64 import b64encode
import gzip
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import zstandard

import forecast_trial as trial
from restore_artifact import restore
from v2_history import require
from v2_replay import digest

REPO = "jtranq/cardano-consensus-commitments"


def from_archive(folder, emit=False):
    """Check the Actions ZIP, its Gzip members and both raw chains before transcoding."""
    receipt = trial.read(trial.OUT/"evidence.json")
    archive, = receipt["archives"]
    require(archive["name"] == "v2-forecast-interop", "wrong archive")
    with TemporaryDirectory() as tmp:
        place = Path(tmp)/"original"
        restore(REPO, str(archive["id"]), archive["digest"], place)
        require(all(digest(place/name) == pin for name,pin in receipt["files"].items()),
                "different original files")
        result = trial.report(place)
        require(result == trial.report(trial.OUT, retained=True), "different retained reports")
        folder.mkdir()
        for producer, _ in trial.DIRECTIONS:
            source = place/(producer+".cbor.gz")
            require(digest(source) == result["load"][producer]["archive"], "changed workload")
            raw = gzip.decompress(source.read_bytes())
            # Use a long window for the two nodes' identical block bytes.
            params = zstandard.ZstdCompressionParameters.from_level(14, window_log=26)
            packed = zstandard.ZstdCompressor(compression_params=params).compress(raw)
            require(zstandard.ZstdDecompressor().decompress(packed) == raw, "transcoding failed")
            name = producer+".cbor.zst"
            (folder/name).write_bytes(packed)
            print("Load receipt", name, sha256(packed).hexdigest(), sha256(raw).hexdigest(), len(raw))
            if emit:
                encoded = b64encode(packed).decode()
                for i in range(0, len(encoded), 4096):
                    print("Load data", name, i, encoded[i:i+4096])


def check(folder):
    report = trial.report(trial.OUT, retained=True)
    receipt = trial.read(folder/"load-receipt.json")
    require(receipt["source"] == digest(trial.OUT/"evidence.json")
            and receipt["conclusion"] == "success", "different source trial")
    for producer, _ in trial.DIRECTIONS:
        name = producer+".cbor.zst"
        pin = receipt["files"][name]
        require(digest(folder/name) == pin["packed"], "changed compressed load")
        raw = zstandard.ZstdDecompressor().decompress((folder/name).read_bytes())
        require(len(raw) == pin["bytes"] and sha256(raw).hexdigest() == pin["raw"], "changed public CBOR")
        expected = report["load"][producer]
        require(trial.audit_load(raw, expected["archive"]) == expected, "changed load result")
        print("Verified both chain copies for producer", producer, expected["commitmentsSha256"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--restore", type=Path, help="download and transcode into a new directory")
    parser.add_argument("--emit", action="store_true", help="include the verified public records in the log")
    args = parser.parse_args()
    if args.restore:
        from_archive(args.restore, args.emit)
    else:
        check(trial.OUT)
