"""Prepare identical private chains for fresh node processes. No signing keys are needed."""

import argparse
from base64 import b64encode
from datetime import datetime
import gzip
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import cbor2
import zstandard

import forecast_trial as trial
from cluster import configure, read, write
from restore_artifact import restore
import v2_pair as pair
from v2_history import require
from v2_replay import ROOT, digest

SEED = ROOT / "readiness/fixed"
DATA = ROOT / "results/qualification"
OUT = DATA / "fixed"
FULL = "full"
STOCK = "stock"
SMALL = ("honest", "stream")
ARCHIVE = "full.cbor.zst"
REPO = "jtranq/cardano-consensus-commitments"
GENESIS = ("byron", "shelley", "alonzo", "conway", "dijkstra")


def emit(name, raw):
    print("Fixed file", name, sha256(raw).hexdigest(), len(raw))
    encoded = b64encode(raw).decode()
    for offset in range(0,len(encoded),4096):
        print("Fixed data", name, offset, encoded[offset:offset+4096])


def compressed(raw):
    params = zstandard.ZstdCompressionParameters.from_level(14, window_log=26)
    result = zstandard.ZstdCompressor(compression_params=params).compress(raw)
    require(zstandard.ZstdDecompressor().decompress(result) == raw, "changed public record")
    return result


def retrieve(target, publish):
    source = read(DATA/"combined.json")
    archive, = [r for r in source["archives"] if r["name"] == "v2-full-size-pair"]
    with TemporaryDirectory() as tmp:
        dest = Path(tmp)/"original"
        restore(REPO, str(archive["id"]), archive["digest"], dest)
        actual = pair.report(dest, True)
        require(read(dest/"summary.json") == source["fullSize"] == actual, "different full-size pair")
        plain = gzip.decompress((dest/"network.cbor.gz").read_bytes())
        result = compressed(plain)
        target.mkdir()
        (target/ARCHIVE).write_bytes(result)
        print("Fixed CBOR", sha256(plain).hexdigest(), len(plain))
        if publish:
            emit(ARCHIVE, result)


def metadata(name):
    if name == FULL:
        return read(DATA/"combined.json")["fullSize"]
    if name == STOCK:
        return read(DATA/"stock-pair/summary.json")
    require(name in SMALL, "unknown private network")
    return read(trial.OUT/"summary.json")["load"][name]


def unpack(name, directory=OUT):
    if name == STOCK:
        path = DATA/"stock-pair/network.cbor.gz"
        require(digest(path) == metadata(name)["archive"], "different stock control")
        plain = gzip.decompress(path.read_bytes())
    else:
        if name == FULL:
            path = directory/ARCHIVE
            pin = read(directory/"source.json")
            require(pin["conclusion"] == "success" and pin["source"] == digest(DATA/"combined.json"),
                    "different full-size source")
        else:
            require(name in SMALL, "unknown chain")
            path = trial.OUT/(name+".cbor.zst")
            pin = read(trial.OUT/"load-receipt.json")["files"][path.name]
        require(digest(path) == pin["packed"], "different compressed chain")
        plain = zstandard.ZstdDecompressor().decompress(path.read_bytes())
        require(len(plain) == pin["bytes"] and sha256(plain).hexdigest() == pin["raw"], "different CBOR")
    record = cbor2.loads(plain)
    require(record["received"] == record["chain"], "original relay mismatch")
    return record


def audit_full():
    record, expected = unpack(FULL), metadata(FULL)
    pair.regenerate(record)
    result = pair.audit_chain(record, signed=True, heap=pair.HEAP, lead=pair.LEAD)
    result.update(pair.check_peer(record, result["perEpoch"]), archive=expected["archive"], plan=record["plan"])
    require(result == expected, "retained pair did not reproduce")
    print("Rechecked original full-size report", result["tip"], result["commitmentsSha256"])


def header_points(record, signed):
    points = []
    previous = None
    for height, raw in enumerate(record["chain"]):
        body, key, ids = trial.clock.decode_block(raw, missing=not signed)
        number, slot, parent = body[:3]
        require(height == number and parent == previous and (not points or slot > points[-1][0]),
                "broken input chain")
        points.append((slot, key.hex(), len(ids)))
        previous = key
    return points


def snapshot_hash(snapshot):
    return sha256(json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def identify(name, record):
    expected = metadata(name)
    points = header_points(record, name != STOCK)
    require(len(points) == expected["blocks"] == 1033
            and sum(p[2] for p in points) == expected["transactions"] == 8919
            and points[-1][:2] == (expected["lastSlot"], expected["tip"])
            and expected["signedCommitments"] == (name != STOCK)
            and expected["genesis"] == record["genesis"] and record["binary"] == expected["binary"]
            and expected["networkMagic"] == pair.MAGIC and expected["epochLength"] == 14000
            and expected["outputs"] == (trial.clock.OUTPUTS if name in SMALL else pair.MAINNET_OUTPUTS)
            and sorted(record["snapshots"]) == list(range(4)), "different archived workload")
    return points, dict(chain=sha256(b"".join(record["chain"])).hexdigest(), tip=expected["tip"],
                        snapshot=snapshot_hash(record["snapshots"][3]), outputs=expected["outputs"],
                        genesis=expected["genesis"], funds=expected["fundsSha256"])


def prepare(name, record, root):
    expected = metadata(name)
    template = record["template"]
    require(template["protocolParams"]["protocolVersion"]["major"] == 10
            and template["epochLength"] == 14000 and template["securityParam"] == 700
            and template["slotLength"] == expected["slotMs"]/1000, "different ledger timing")
    # The original public Byron certificate and unused balance address were
    # not archived. Use one fixed replacement across binaries, varying only
    # start and slot length by chain. All chains transition to Conway at 0.
    with TemporaryDirectory() as tmp:
        seed = Path(tmp)
        for era in GENESIS:
            file = era+"-genesis.json"
            if era == "shelley":
                write(seed/file, template)
            else:
                (seed/file).write_bytes((SEED/file).read_bytes())
        configure(seed, root, pair.MAGIC, k=700, slot=template["slotLength"],
                  start=int(datetime.fromisoformat(template["systemStart"]).timestamp()))
    write(root/"shelley-genesis.json", template)
    actual = pair.seed_outputs(root, expected["outputs"], stream=True)
    require(actual == expected["genesis"] and digest(root/"funds.json") == expected["fundsSha256"],
            "regenerated different genesis or output set")
    config = read(root/"config.json")
    if name in SMALL:
        saved = record["settings"]
        for era in GENESIS[1:]:
            key = era.title()+"GenesisHash"
            require(config[key] == saved[key], "changed "+key)
        config = saved | dict(ByronGenesisHash=config["ByronGenesisHash"])
    config["TraceOptions"] = config["TraceOptions"] | {
        "ChainDB.InitChainSelEvent": dict(severity="Debug", maxFrequency=100000)}
    write(root/"config.json", config)
    require(config["TestConwayHardForkAtEpoch"] == 0, "different starting era")
    return {k:digest(root/k) for k in ["config.json", *[e+"-genesis.json" for e in GENESIS]]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--retrieve", type=Path)
    parser.add_argument("--emit", action="store_true")
    args = parser.parse_args()
    if args.retrieve:
        retrieve(args.retrieve, args.emit)
    else:
        audit_full()
