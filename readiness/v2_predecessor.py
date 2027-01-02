"""Offline, fixture-specific Conway checkpoint experiment. Never opens a node database for writing."""

import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
import zlib

import cbor2

import fixtures
from archive import blocks, unpack
from check_independent import require
import independent_v2 as original
from independent_ledger import snapshot
from replay_mainnet import START
from v2_replay import COLUMNS, ROOT, digest, observations, predecessor
from v2_window import ledger_stats

TABLES = "f866dc7fadc03ea4ffac981077ba3adc92ef0d84c2f37efc648b01318df6a4b3"
META = "76ab22da236bb0a7fb2b5e32d9ad0d7a21ea654a7b514904ecd595b5fe8be7fc"
PROJECTED = "0b526575f45f24eaf8d6801c23bce61fbf960e48005b77cff7320c92f3eabd78"
EXPECTED = {
    "original": original.STATE,
    "envelope": "332b211d0a45ebf68127e87c3a78d885ac5405e1f92d6397a3dcfc69e384fe2a",
    "no-go-wrapper": "baf5b71e70d40052dcc66b873697ee1038285de570bd95dbabe7cc1c5c13d5cd",
    "projected": PROJECTED,
}
MAPS = [
    # Live StakePoolState, then the mark, set and go StakePoolSnapShot maps.
    # Offsets and cardinalities are valid only for original.STATE.
    (2720005, 46699520, 2940, 0),
    (341379520, 341921306, 2940, 4),
    (432081320, 432623241, 2940, 4),
    (522844557, 523383853, 2928, 4),
]
RESULT = ROOT / "results/qualification/predecessor-639.json"


def pool_edits(stream, start, end, count, vrf_index):
    """Preserve each encoded field. Insert the absent optional BLS key immediately after VRF."""
    stream.seek(start)
    decoder = cbor2.CBORDecoder(stream)
    require(stream.read(1) == b"\xbf", "wrong pool map")
    edits = []
    seen = set()
    for _ in range(count):
        pool = original.width(decoder.decode(), 28)
        require(pool not in seen, "duplicate pool")
        seen.add(pool)
        pos = stream.tell()
        require(stream.read(1) == b"\x8a", "wrong pool record")
        edits.append((pos, b"\x8a", b"\x8b"))
        for index in range(10):
            value = decoder.decode()
            if index == vrf_index:
                original.width(value)
                edits.append((stream.tell(), b"", b"\x80"))
    require(stream.read(1) == b"\xff" and stream.tell() == end, "wrong end of pool map")
    return edits


def project(data, variant="projected"):
    """Convert this exact pre-Dijkstra fixture, or reproduce one of the failing controls."""
    require(sha256(data).hexdigest() == original.STATE, "wrong predecessor state")
    if variant == "original":
        return data
    require(variant in EXPECTED, "unknown layout")
    # The fourth Shelley field is an absent Peras round. The outer legacy
    # two-field ExtLedgerState is still supported by the pinned decoder.
    edits = [(251, b"\x84", b"\x83"), (613793247, b"\x80", b"")]
    if variant != "envelope":
        stream = BytesIO(data)
        for row in MAPS:
            edits.extend(pool_edits(stream, *row))
        # Mark includes the creation epoch and zero committee size. Set
        # contains an empty committee. Go is a singleton list.
        edits += [(251228680, b"", b"\x83"),
                  (341921306, b"", cbor2.dumps(639) + b"\x00\x82"),
                  (432623241, b"", b"\x80" if variant == "no-go-wrapper" else b"\x80\x81")]
    parts = []
    offset = 0
    for pos, old, new in sorted(edits):
        require(pos >= offset and data[pos:pos + len(old)] == old, "inconsistent layout edit")
        parts.extend([memoryview(data)[offset:pos], new])
        offset = pos + len(old)
    parts.append(memoryview(data)[offset:])
    result = b"".join(parts)
    require(sha256(result).hexdigest() == EXPECTED[variant], "unexpected output bytes")
    return result


def check_views(data, result):
    """Reconstruct both complete distributions independently on each side of the edit."""
    require(sha256(result).hexdigest() == PROJECTED, "wrong projected state")
    old, _ = original.derive(data)
    report = {}
    # New offsets include the inserted fields in the preceding pool maps.
    for role, table, start, stop in (
        ("current", old[0], 341927192, 432632067),
        ("forecast", old[1], 251231621, 341927187),
    ):
        new, info = snapshot(result[start:stop])
        require(new == table, "changed " + role + " distribution")
        report[role] = dict(**info, root=original.Tree(new).root.hex())
    return report


def crc_tables(path):
    value = 0
    with path.open("rb") as f:
        while data := f.read(8 << 20):
            value = zlib.crc32(data, value)
    return value


def checksum(data, tables):
    # Ouroboros.Consensus.Util.CRC.crcOfConcat hashes the two decimal CRCs.
    return zlib.crc32(f"{zlib.crc32(data)}{tables}".encode("ascii"))


def stage(source, dest, variant="projected"):
    """Make a fresh copy. A failed analyser restore can discard a snapshot."""
    require(digest(source / "tables") == TABLES and digest(source / "meta") == META,
            "wrong original tables or metadata")
    raw = (source / "state").read_bytes()
    meta = json.loads((source / "meta").read_bytes())
    tables = crc_tables(source / "tables")
    require(meta["checksum"] == checksum(raw, tables), "original snapshot checksum")
    data = project(raw, variant)
    meta["checksum"] = checksum(data, tables)
    dest.mkdir(parents=True)
    (dest / "state").write_bytes(data)
    shutil.copyfile(source / "tables", dest / "tables")
    require(digest(dest / "tables") == TABLES, "table copy differs")
    (dest / "meta").write_text(json.dumps(meta, separators=(",", ":")))
    return dict(stateSha256=EXPECTED[variant], tablesSha256=TABLES, bytes=len(data),
                checksum=meta["checksum"])


def prefix(db):
    predecessor(db)
    base = db / "immutable/08848"
    data = base.with_suffix(".chunk").read_bytes()
    index = base.with_suffix(".secondary").read_bytes()
    for entry in blocks(data, index, 8848):
        yield 640, *entry


def control(db, path, *, legacy):
    columns = COLUMNS[:5] + COLUMNS[7:] if legacy else COLUMNS
    with path.open(newline="") as ledger:
        items = list(observations(ledger, prefix(db), START, columns=columns))
    require(len(items) == 1066, "wrong control length")
    return dict(firstSlot=items[0][1][1], lastSlot=items[-1][1][1], tip=items[-1][2].hex(),
                transactions=sum(len(item[3]) for item in items), stats=ledger_stats(path))


TOOLS = {
    "11.1.0": "94f3bc9105abe7a96babf0e8760d5688b55662694a0bc53d6576b1c4888036dd",
    "11.2.4": "1b9d2446c4f0184d5a8d5bae8985d19a623f6eb48f642c35421e72aaaa045447",
    "converter": "d6c95197711fee098392a5f732463cb4866797618032fc387e032f6796ee1b53",
}
ERRORS = {"original": [252, "Size mismatch when decoding ShelleyLedgerState."],
          "envelope": [2720037, "Size mismatch when decoding Record RecD."],
          "no-go-wrapper": [432632069, "expected list len"]}


def inputs(work, cache=None):
    """Only fetch bytes with previously published digests. Avoid overwriting a previous restore."""
    pins = {name: key for key, name in (line.split() for line in fixtures.MANIFEST.read_text().splitlines())}
    if cache is None:
        fixtures.fetch(f"{fixtures.AMARU}/{fixtures.POINT}.tar.zst", work / "start.tar.zst",
                       pins["start.tar.zst"])
    else:
        require(digest(cache / "start.tar.zst") == pins["start.tar.zst"], "wrong source archive")
        (work / "start.tar.zst").symlink_to((cache / "start.tar.zst").resolve())
    fixtures.ledger(work)
    return work / "full/db/ledger" / str(START)


def immutable(db, number, cache=None):
    name = f"{number:05}.tar.zst"
    pin, = (line.split()[0] for line in fixtures.MANIFEST.read_text().splitlines()
            if line.endswith("  downloads/" + name))
    if cache is None:
        file = db.parent / "downloads" / name
        fixtures.fetch(fixtures.CLOUD + "/" + name, file, pin)
    else:
        file = cache / "downloads" / name
        require(digest(file) == pin, "wrong archive " + name)
    for suffix, data in unpack(file, number).items():
        with (db / f"immutable/{number:05}.{suffix}").open("xb") as f:
            f.write(data)


def check_config(config, legacy):
    manifest, prefix = ((fixtures.MANIFEST, "config-11.1/") if legacy
                        else (ROOT / "fixtures.sha256", "config/"))
    pins = {name[len(prefix):]: key for key, name in
            (line.split() for line in manifest.read_text().splitlines()) if name.startswith(prefix)}
    require(len(pins) == 6 and all(digest(config / file) == key for file, key in pins.items()),
            "mainnet configuration changed")
    return config / "mainnet-config.json"


def reproduce(work, cache, old, new, old_config, new_config):
    from tempfile import TemporaryDirectory
    require(digest(old / "db-analyser") == TOOLS["11.1.0"]
            and digest(new / "db-analyser") == TOOLS["11.2.4"]
            and digest(new / "snapshot-converter") == TOOLS["converter"], "unexpected release tools")
    config = check_config(new_config, False)
    legacy = check_config(old_config, True)
    work.mkdir()
    source = inputs(work, cache)
    failures = {}
    for variant, (position, error) in ERRORS.items():
        with TemporaryDirectory(dir=work) as scratch:
            folder = Path(scratch)
            snapshot_in = folder / "source" / str(START)
            stage(source, snapshot_in, variant)
            target = folder / "target" / str(START)
            target.parent.mkdir()
            command = [new / "snapshot-converter", "convert", "--config", config, "--snapshot-in",
                       snapshot_in, "--snapshot-out", target, "+RTS", "-N1", "-A32m", "-M11000m", "-RTS"]
            log = work / (variant + ".log")
            with log.open("xb") as f:
                status = subprocess.run(command, stdout=f, stderr=subprocess.STDOUT)
            require(status.returncode == 1 and f'DeserialiseFailure {position} "{error}' in log.read_text(),
                    "unexpected conversion outcome for " + variant)
            failures[variant] = dict(position=position, error=error, stateSha256=EXPECTED[variant])
            print("Confirmed decoder rejection", variant, position, flush=True)
    controls = []
    for label, tools, conf in (("original", old, legacy), ("projected", new, config)):
        with TemporaryDirectory(dir=work) as scratch:
            db = Path(scratch) / "db"
            snap = db / "ledger" / str(START)
            record = stage(source, snap, label)
            if label == "projected":
                views = check_views((source / "state").read_bytes(), (snap / "state").read_bytes())
            (db / "immutable").mkdir()
            for number in range(8844, 8849):
                immutable(db, number, cache)
            output = work / ("run-" + label)
            output.mkdir()
            path = output / "ledger.csv"
            cmd = [tools / "db-analyser", "--verbose", "--config", conf, "--db", db, "--in-mem",
                   "--num-blocks-to-process", "1066", "--benchmark-ledger-ops", "--out-file", path,
                   "--analyse-from", str(START), "+RTS", "-N1", "-T", "-s", "-A32m", "-M11000m", "-RTS"]
            log = output / "analyser.log"
            with log.open("xb") as f:
                subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, check=True)
            require(" LedgerApply" in log.read_text() and "] Done" in log.read_text(), "incomplete control")
            controls.append(control(db, path, legacy=label == "original"))
            print("Validated", label, controls[-1], flush=True)
    require(controls[0] == controls[1], "different upstream validation observations")
    return dict(tools=TOOLS, checkpoint=START, controls=failures, projected=record,
                views=views, matched=controls[0])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--cache", type=Path, help="optional start.tar.zst and downloads/08844–08848")
    parser.add_argument("--legacy", type=Path, nargs=2, required=True, metavar=("BIN", "CONFIG"))
    parser.add_argument("--current", type=Path, nargs=2, required=True, metavar=("BIN", "CONFIG"))
    args = parser.parse_args()
    outcome = reproduce(args.work, args.cache, args.legacy[0], args.current[0],
                        args.legacy[1], args.current[1])
    require(outcome == json.loads(RESULT.read_bytes()), "different checkpoint experiment")
    print("Both stock releases matched at", outcome["matched"]["lastSlot"])
