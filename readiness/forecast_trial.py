"""Interoperate the optional streaming Consensus patch with the frozen v2 producer."""

import argparse
from base64 import b64encode
import gzip
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import cbor2
import zstandard

import v2_activation as activation
import v2_clock as clock
from cluster import configure, generate, read, write
import forecast_cost as cost
from v2_replay import CODEC, CODEC_PATH, MODULE_PATH, ROOT, build_inputs, digest
from v2_history import require

PATCH = ROOT / "upstream/forecast.patch"
PIN = ROOT / "upstream/forecast.json"
OUT = cost.OUT / "interop"
DIRECTIONS = (("honest", "stream"), ("stream", "honest"))
RETAIN = ("activation.cbor.zst", "summary.json")


def tools(build, cli, stock):
    build_inputs(build, analyser=False)
    ids = activation.tools(build/"honest", cli, stock)
    ids.update({k: digest(build/k) for k in ("stream", "stream-check", "stream.plan.json",
                                            "stream.inputs", "check-lifecycle")})
    ids.update(patch=read(PIN), historical=digest(cost.history.RESULT))
    check_tools(ids)
    return ids


def check_tools(ids):
    pin = read(PIN)
    require(pin == ids["patch"] and pin["sha256"] == digest(PATCH)
            and ids["historical"] == digest(cost.history.RESULT), "wrong streaming sources")
    require({k: ids[k] for k in ("binary","plan")} == cost.release()
            and ids["stream.plan.json"] == ids["plan"]
            and ids["cli"] == activation.CLI_SHA256 and ids["stock"] == activation.NODE_SHA256
            and len({ids[k] for k in ("binary","stream","early","stock","incorrect")}) == 5
            and ids["stream-check"] != ids["check-lifecycle"], "wrong streaming tools")
    receipt = [(CODEC_PATH, CODEC), (MODULE_PATH, pin["moduleSha256"])]
    receipt.extend((k, ids[k]) for k in ("stream","stream.plan.json","stream-check"))
    text = "".join(f"{value}  {path}\n" for path, value in receipt)
    require(ids["stream.inputs"] == sha256(text.encode()).hexdigest(), "wrong link receipt")


def binary(ids, name):
    return ids["binary" if name == "honest" else name]


def run(folder, build, cli, stock):
    folder.mkdir()
    ids = tools(build, cli, stock)
    data = dict(tools=ids, transitions={}, faults={})
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        seed = work/"seed"
        generate(cli, seed, magic=clock.MAGIC)
        configure(seed, work/"history", clock.MAGIC)
        cost.history.compare(build/"stream-check", work/"history/config.json")
        for producer, relay in DIRECTIONS:
            print("Transition", producer, "to", relay, flush=True)
            path = work/producer
            path.mkdir()
            result = activation.positive(build/producer, cli, path, stock, relay_binary=build/relay)
            result.update(producer=digest(build/producer), relay=digest(build/relay))
            data["transitions"][producer] = result
        for fault, peer in zip(activation.FAULTS, (build/"early", stock, build/"incompatible"), strict=True):
            path = work/fault
            path.mkdir()
            result = activation.negative(build/"stream", peer, cli, path, fault)
            result.update(producer=digest(peer), relay=digest(build/"stream"))
            data["faults"][fault] = result
        (folder/RETAIN[0]).write_bytes(zstandard.ZstdCompressor(level=5).compress(cbor2.dumps(data)))
        details = clock.populate(seed, read(clock.DATA/"weights.json"))
        for producer, relay in DIRECTIONS:
            print("Private traffic", producer, "to", relay, flush=True)
            record = clock.trial(build/producer, cli, seed, details, work/("load-"+producer),
                                 relay_binary=build/relay)
            record["relay"] = digest(build/relay)
            with gzip.GzipFile(folder/(producer+".cbor.gz"), "wb", compresslevel=1, mtime=0) as stream:
                cbor2.dump(record, stream)
            del record
    require(tools(build, cli, stock) == ids, "changed trial tools")


def transitions(folder):
    path = folder/RETAIN[0]
    data = cbor2.loads(zstandard.ZstdDecompressor().decompress(path.read_bytes()))
    ids = data["tools"]
    check_tools(ids)
    result = dict(tools=ids, activationSha256=digest(path), transitions={}, faults={})
    require(set(data["transitions"]) == {"honest","stream"} and set(data["faults"]) == set(activation.FAULTS),
            "missing transition or rejection")
    for producer, relay in DIRECTIONS:
        trial = data["transitions"][producer]
        require((trial["producer"], trial["relay"]) == (binary(ids, producer), binary(ids, relay)),
                "wrong transition roles")
        result["transitions"][producer] = activation.check_valid(trial, True)
    for fault, peer in zip(activation.FAULTS, ("early","stock","incorrect"), strict=True):
        trial = data["faults"][fault]
        require((trial["producer"], trial["relay"]) == (ids[peer], ids["stream"]), "wrong control roles")
        result["faults"][fault] = activation.check_rejection(trial, fault)
    return result


def workload(load, ids):
    require(set(load) == {"honest","stream"}, "incomplete mixed network")
    a, b = load["honest"], load["stream"]
    require(a["demandSha256"] == b["demandSha256"] and a["fundsSha256"] == b["fundsSha256"]
            and a["genesis"] != b["genesis"] and a["tip"] != b["tip"], "unmatched workload")
    for producer, relay in DIRECTIONS:
        r = load[producer]
        require((r["binary"], r["relay"]) == (binary(ids, producer), binary(ids, relay))
                and r["signedCommitments"] is True and r["networkMagic"] == clock.MAGIC
                and r["cli"] == ids["cli"] and r["traffic"] == digest(clock.capacity.TRAFFIC)
                and r["pools"] == 2875 and r["outputs"] == clock.OUTPUTS and r["blocks"] == 1033
                and r["transactions"] == 8919 and r["scripts"] == 2230
                and r["rejection"] == "PlutusV2 evaluation failed" and len(r["perEpoch"]) >= 3
                and len(r["boundaryProofs"]) == len(r["perEpoch"]), "different trial roles or load")
        require(len(r["roots"]) == len(r["perEpoch"])+1
                and all(p["roots"] == r["roots"][i:i+2] and p["valid"] == 2*r["pools"]
                        and p["rejected"] == 7*p["valid"] for i,p in enumerate(r["boundaryProofs"])),
                "unlinked proof reports")
        require(all(sum(e[k] for e in r["perEpoch"]) == r[k] for k in ("blocks","transactions","scripts"))
                and r["firstStakeChange"] == activation.PAYMENT*r["perEpoch"][0]["deposits"] > 0,
                "inconsistent stake change or epoch counts")


def audit_load(raw, archive):
    record = cbor2.loads(raw)
    summary, rows = clock.audit(record, "candidate")
    summary.update(relay=record["relay"], archive=archive)
    return summary, rows


def report(folder, create=False, retained=False):
    result = transitions(folder)
    path = folder/RETAIN[1]
    if retained:
        receipt = read(folder/"evidence.json")
        require(receipt["conclusion"] == "success" and receipt["files"] ==
                {name:digest(folder/name) for name in RETAIN}, "changed retained files")
        result["load"] = read(path)["load"]
    else:
        result["load"] = {}
        for producer, _ in DIRECTIONS:
            archive = folder/(producer+".cbor.gz")
            result["load"][producer], _ = audit_load(gzip.decompress(archive.read_bytes()), digest(archive))
    workload(result["load"], result["tools"])
    if create:
        write(path, result)
        for name in RETAIN:
            encoded = b64encode((folder/name).read_bytes()).decode()
            for i in range(0,len(encoded),2048):
                print("Interop data", name, i, encoded[i:i+2048])
    require(read(path) == result, "different interoperation report")
    print("Interop receipts", *(digest(folder/name) for name in RETAIN))
    for producer, relay in DIRECTIONS:
        print(producer, "to", relay, result["transitions"][producer]["blocks"], "transition blocks,",
              result["load"][producer]["blocks"], "load blocks")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?")
    parser.add_argument("--run", type=Path, nargs=3, metavar=("BUILD","CLI","STOCK"))
    args = parser.parse_args()
    if args.run:
        if not args.folder:
            parser.error("give a new trial directory")
        run(args.folder, *(p.resolve() for p in args.run))
    report(args.folder or OUT, create=bool(args.run), retained=args.folder is None)
