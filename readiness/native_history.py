"""Check the candidate's cold, primed and promoted election digests on historical pool maps."""

import argparse
from fractions import Fraction
import gzip
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from urllib.request import urlopen

import cbor2

from archive import INDEX, decode as decode_block, first_chunk, unpack
from v2_blocks import URL
from v2_history import DATA, END, FIRST, ROOT, history, require
from election import Distribution, combine, consensus
import independent_v2 as other
from pair_input import trie

MAGIC = 20261228
POINT = "191116786.dc0ddf012ab72b81a89f2a4c2f8047e4bb829b2e49ad61e00eca10ff446c4f55"
CORPUS = DATA / "historical-pd.cbor.gz"
RESULT = DATA / "native-history.json"


def raw_distribution(data, expected_hash):
    """Locate nesPd in this exact family of versioned snapshots."""
    require(sha256(data).hexdigest() == expected_hash, "wrong ledger state")
    start = data.rfind(b"\x82\xbf\x58\x1c")
    require(start >= 0, "missing pool distribution")
    suffix = BytesIO(data[start:])
    cbor2.load(suffix)
    raw = data[start:start + suffix.tell()]
    require(cbor2.load(suffix) is None and type(cbor2.load(suffix)) is int
            and cbor2.load(suffix) == [], "unexpected Shelley trailer")
    cbor2.load(suffix)
    require(not suffix.read(1), "trailing state bytes")
    return bytes(raw)


def sources():
    rows = json.loads((DATA / "handoffs.json").read_bytes())
    return {639: (POINT, other.STATE), **{r["epoch"]: (r["point"], r["stateSha256"])
                                        for r in rows}}


def sample(epoch, pins):
    n = first_chunk(epoch + 1) - 1 if epoch == 639 else first_chunk(epoch)
    name = f"{n:05}.tar.zst"
    with urlopen(URL + name, timeout=120) as response:
        raw = response.read(128 << 20)
    require(sha256(raw).hexdigest() == pins["downloads/" + name], "archive hash")
    files = unpack(BytesIO(raw), n)
    data, index = files["chunk"], files["secondary"]
    offsets = list(INDEX.iter_unpack(index))
    if epoch == 639:
        return data[offsets[-1][0]:]
    require(offsets[0][0] == 0 and len(offsets) > 1, "missing epoch start")
    return data[:offsets[1][0]]


def download():
    from audit_handoffs import state

    pins = {p: h for h, p in (line.split() for line in
                             (ROOT / "readiness/inputs.sha256").read_text().splitlines())}
    return dict(distributions={e: raw_distribution(state(point), digest)
                               for e, (point, digest) in sources().items()},
                blocks=[sample(e, pins) for e in range(639, END)])


def decode(raw):
    stream = BytesIO(raw)
    observed, total = cbor2.load(stream)
    require(not stream.read(1) and type(total) is int and total > 0, "invalid distribution")
    table = {}
    for pool, (ratio, amount, vrf) in observed.items():
        require(type(amount) is int and amount >= 0 and ratio == Fraction(amount, total),
                "invalid individual stake")
        table[other.width(pool, 28)] = (amount, other.width(vrf))
    require(sum(n for n, _ in table.values()) == total, "wrong total stake")
    return table


def encode(table):
    total = sum(n for n, _ in table.values())
    raw = cbor2.dumps([{p: [Fraction(n, total), n, v] for p, (n, v) in sorted(table.items())},
                       total])
    require(decode(raw) == table, "distribution round trip")
    return raw


def root(table):
    actual = other.Tree(table).root
    require(actual == Distribution((k, a, v) for k, (a, v) in table.items()).root,
            "distribution root disagreement")
    return actual


def commitment(e, slot, ids, a, b):
    state = other.elections(e, a, b)
    tx, _ = other.transactions(ids)
    result = other.commitment(MAGIC, slot, e, tx, state)
    require(result == combine(MAGIC, slot, e, trie(ids), consensus(e, a, b)),
            "sample digest disagreement")
    return result


def prepare():
    fixtures = cbor2.loads(gzip.decompress(CORPUS.read_bytes()))
    archive, blocks = fixtures["distributions"], fixtures["blocks"]
    require(len(blocks) == 31, "wrong block count")
    require(archive.keys() == sources().keys(), "incomplete raw distribution set")
    tables = {e: decode(raw) for e, raw in archive.items()}
    replacements = {}

    def observe(e, table, wrong):
        if e in tables:
            require(tables[e] == table, f"raw nesPd and reconstruction disagree at {e}")
        tables[e] = table
        if wrong is not None:
            replacements[e] = wrong

    _, reference, records = history(observe=observe)
    require(sorted(tables) == list(range(FIRST - 1, END + 1)), "incomplete active maps")
    roots = {e: root(table) for e, table in tables.items()}
    early = roots | {e: root(table) for e, table in replacements.items()}
    predecessor = json.loads((DATA / "independent.json").read_bytes())
    require([roots[e].hex() for e in (639, 640)] ==
            predecessor["comparisons"]["historical"]["roots"], "initial pair")
    for r in records:
        e = r["epoch"]
        require([roots[e].hex(), roots[e+1].hex()] == [r["current"], r["forecast"]],
                "historical pair")
        if e in replacements:
            require(early[e].hex() == r["earlyReplacement"]["root"], "early root")
    pairs, claims, report = [], [], []
    for e in range(FIRST - 1, END + 1):
        active = archive[e] if e in archive else encode(tables[e])
        altered = encode(replacements[e]) if e in replacements else b""
        pairs.append([active, altered])
        if e == END:
            continue
        slot = 191116786 if e == 639 else int(reference[e]["firstSlot"])
        raw = blocks[e - 639]
        stream = BytesIO(raw[3:])
        cbor2.load(stream)
        header, block_hash, ids = decode_block(raw, 0, 3, stream.tell(), len(raw))
        require(header[1] == slot, "wrong sample slot")
        if e == 639:
            require(block_hash.hex() == POINT.split(".")[1], "predecessor hash")
        else:
            prior = POINT.split(".")[1] if e == 640 else reference[e - 1]["tip"]
            require(header[2].hex() == prior, "wrong epoch parent")
        target = commitment(e, slot, ids, roots[e], roots[e+1])
        wrong = commitment(e, slot, ids, early[e], early[e+1])
        claims.append([slot, target, wrong])
        report.append(dict(epoch=e, slot=slot, block=block_hash.hex(), transactions=len(ids),
                           target=target.hex(), early=wrong.hex()))
    changed = [r["epoch"] for r in report if r["target"] != r["early"]]
    require(changed == [646, 647, 649, 650, 655, 656, 668, 669], "wrong sensitive epochs")
    result = dict(network=MAGIC, maps=len(tables),
                  rows=sum(map(len, tables.values())), rawMaps=len(archive),
                  rawRows=sum(len(tables[e]) for e in archive), changed=changed,
                  sourceBytes={str(e): sha256(raw).hexdigest() for e, raw in archive.items()},
                  claims=report)
    return pairs, claims, blocks, result


def compare(oracle, config):
    pairs, claims, blocks, report = prepare()
    require(report == json.loads(RESULT.read_bytes()), "changed reference cases")
    with TemporaryDirectory() as folder:
        samples = Path(folder) / "blocks.cbor"
        samples.write_bytes(cbor2.dumps(blocks))
        run([str(oracle), "--history", str(config), str(samples)], pairs, claims)


def run(cmd, pairs, claims):
    good = subprocess.run(cmd, input=cbor2.dumps([pairs, claims]), timeout=90, capture_output=True)
    if good.returncode:
        raise RuntimeError("historical comparison failed " + good.stderr[-1000:].decode(errors="replace"))
    print(good.stdout.decode(), end="", flush=True)
    # Supply a real early replacement as the correct forecast, holding the
    # independently reconstructed target fixed. Fail at the preceding epoch.
    index = 656 - (FIRST - 1)
    pairs[index][0] = pairs[index][1]
    bad = subprocess.run(cmd, input=cbor2.dumps([pairs, claims]), timeout=90, capture_output=True)
    require(bad.returncode != 0 and b"historical pair 655 digest" in bad.stderr,
            "candidate did not detect wrong forecast at the expected position")
    print("Candidate rejected a premature VRF replacement at the epoch 655 forecast.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--candidate", type=Path, nargs=2, metavar=("ORACLE", "CONFIG"))
    args = parser.parse_args()
    if args.fetch:
        require(download() == cbor2.loads(gzip.decompress(CORPUS.read_bytes())),
                "original distribution bytes changed")
    if args.candidate:
        compare(*args.candidate)
    else:
        _, _, _, actual = prepare()
        require(actual == json.loads(RESULT.read_bytes()), "changed reference cases")
        print("Checked 31 Python expectations. Use --candidate for the Haskell comparison.")
