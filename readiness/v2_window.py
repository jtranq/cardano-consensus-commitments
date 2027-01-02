"""Full-validation diagnostic from a pinned native checkpoint through epoch 677."""

import argparse
import csv
from hashlib import blake2b, sha256
import json
from pathlib import Path
import resource
import shutil
from struct import Struct
import subprocess
import time

import archive
from check_independent import require, tx_cases
from election_fork import identity
from pair_input import MAGIC, h
from v2_ledger_fixture import PARENT, RESULT, STATE
from v2_replay import (BLOCK, ROOT, analyse, build_inputs, checked_replay, digest,
                       observations, unpack)

SLOT = 205977556
COUNT = 55547
FIRST, STOP = 9535, 9588
SCAN = RESULT.with_name("window-674.json")
STOCK = RESULT.with_name("stock-674.json")
BUCKET = "https://storage.googleapis.com/cdn.aggregator.release-mainnet.api.mithril.network/cardano-database"
RTS = ("-A32m", "-M11000m")


def pins():
    files = {}
    for path in (ROOT / "fixtures.sha256", ROOT / "readiness/window-674.sha256"):
        for line in path.read_text().splitlines():
            key, name = line.split("  ")
            require(name not in files, "duplicate archive pin")
            files[name] = key
    names = {f"downloads/{n:05}.tar.zst" for n in range(FIRST, STOP + 1)}
    names.add("downloads/ancillary.tar.zst")
    names.update(f"config/mainnet-{n}.json" for n in
                 ("config", "checkpoints", "byron-genesis", "shelley-genesis",
                  "alonzo-genesis", "conway-genesis"))
    require(files.keys() == names, "incomplete mainnet fixtures")
    return files


def prepare(work, build, cache):
    """Use either a complete offline cache or the pinned node checkout and CDN."""
    work.mkdir()
    if cache is None:
        require(build is not None, "offline preparation needs --cache")
        cache = work
        (work / "downloads").mkdir()
        (work / "config").mkdir()
        for name in pins():
            target = work / name
            if name.startswith("config/"):
                shutil.copyfile(build / "node/configuration/cardano" / target.name, target)
                continue
            key = ("ancillary/mainnet-e674-i9537.ancillary.tar.zst"
                   if target.name == "ancillary.tar.zst" else "immutable/" + target.name)
            subprocess.run(["curl", "-fsSL", "--retry", "4", "--max-time", "600",
                            BUCKET + "/" + key, "-o", target], check=True)
    for name, key in pins().items():
        require(digest(cache / name) == key, "wrong input " + name)
    db = work / "db"
    (db / "immutable").mkdir(parents=True)
    subprocess.run(["tar", "--zstd", "-xf", cache / "downloads/ancillary.tar.zst",
                    "-C", db, "ledger/" + str(SLOT)], check=True)
    require(digest(db / "ledger" / str(SLOT) / "state") == STATE, "wrong checkpoint")
    for n in range(FIRST, STOP + 1):
        files = archive.unpack(cache / f"downloads/{n:05}.tar.zst", n)
        for suffix, data in files.items():
            (db / f"immutable/{n:05}.{suffix}").write_bytes(data)
    return cache / "config/mainnet-config.json"


def chain(db):
    """Include the last block of 9535 as an anchor and just the first block of 9588 as a witness."""
    def chunk(n):
        base = db / f"immutable/{n:05}"
        return archive.blocks(base.with_suffix(".chunk").read_bytes(),
                              base.with_suffix(".secondary").read_bytes(), n)

    prior = None
    for header, key, _, _ in chunk(FIRST):
        prior = (header[0], header[1], key)
    require(prior == (14342237, SLOT, bytes.fromhex(PARENT)), "wrong starting point")
    for n in range(FIRST + 1, STOP + 1):
        for header, key, ids, width in chunk(n):
            height, slot, parent = header[:3]
            require(height == prior[0] + 1 and slot > prior[1] and parent == prior[2],
                    "disconnected historical input")
            prior = (height, slot, key)
            yield 208 + (slot - 4492800) // archive.SLOTS, header, key, ids, width
            if n == STOP:
                return


def scan(db, ledger=None):
    source = chain(db) if ledger is None else observations(ledger, chain(db), SLOT)
    report = {}
    for epoch, header, key, ids, width in source:
        point = [header[0], header[1], key.hex()]
        if str(epoch) not in report:
            row = report[str(epoch)] = dict(first=point, blocks=0, transactions=0, blockBytes=0)
            order, issuers, pools = sha256(), sha256(), set()
        row["last"] = point
        row["blocks"] += 1
        row["transactions"] += len(ids)
        row["blockBytes"] += width
        order.update(archive.RECORD.pack(header[1], epoch, len(ids)))
        pool = blake2b(header[3], digest_size=28).digest()
        pools.add(pool)
        issuers.update(pool + h(header[4]))
        row.update(issuerPools=len(pools), orderSha256=order.hexdigest(),
                   issuerSha256=issuers.hexdigest())
    require(report == json.loads(SCAN.read_bytes()) and sum(r["blocks"] for r in report.values()) == COUNT,
            "wrong original mainnet window")
    return report


def ledger_stats(path):
    """Digest only deterministic fields. Timing, allocation and GC depend on the host."""
    trace = sha256()
    layout = Struct(">6Q")
    count = steps = tx_bytes = 0
    with path.open(newline="") as f:
        rows = csv.reader(f, delimiter="\t")
        next(rows)
        for row in rows:
            fields = list(map(int, row))
            trace.update(layout.pack(*fields[:2], *fields[-4:]))
            count += 1
            steps += fields[-1]
            tx_bytes += fields[-2]
    return dict(blocks=count, executionSteps=steps, transactionBytes=tx_bytes,
                observationsSha256=trace.hexdigest())


def paths(db):
    """Exercise every proof independently of the native ledger, with a test domain."""
    roots = sha256()
    valid = rejected = count = 0
    for _, _, _, ids, _ in chain(db):
        proof = tx_cases(ids)
        roots.update(bytes.fromhex(proof["root"]))
        valid += proof["valid"]
        rejected += proof["rejected"]
        count += 1
    return dict(blocks=count, valid=valid, rejected=rejected, transactionRootsSha256=roots.hexdigest())


def compare_window(rows, reference, checkpoint):
    require([r["epoch"] for r in rows] == [674, 675, 676, 677], "incomplete boundary coverage")
    for row in rows:
        original = reference[str(row["epoch"])]
        require(all(row[k] == original[k] for k in
                    ("blocks", "transactions", "blockBytes", "issuerPools", "orderSha256", "issuerSha256"))
                and row["firstSlot"] == original["first"][1]
                and [row["lastSlot"], row["tip"]] == original["last"][1:], "wrong mainnet observations")
        proof = row["ledger"]["proofs"]
        require(proof["roots"] == [row["current"], row["forecast"]]
                and proof["valid"] == row["pools"] + row["forecastPools"]
                and proof["rejected"] == 7 * proof["valid"]
                and row["pools"] == row["issuerPools"] + row["poolsWithoutBlocks"]
                and row["paths"] == dict(valid=row["transactions"], rejected=5 * row["transactions"]),
                "incomplete proof coverage")
    for a, b in zip(rows, rows[1:]):
        require(a["forecast"] == b["current"], "forecast failed to promote")
        require(a["ledger"]["forecast"] == b["ledger"]["current"],
                "promoted credential snapshot differs")
    initial = rows[0]["ledger"]
    require(initial["proofs"] == checkpoint["proofs"], "different initial proof transcript")
    for role in ("current", "forecast"):
        require(all(initial[role][k] == checkpoint[role][k] for k in
                    ("credentials", "registrations", "included", "zero", "stake")),
                "initial snapshot differs")


def independent(db, out):
    checkpoint = json.loads(RESULT.read_bytes())
    with (out / "roots.bin").open("rb") as stream:
        slot, epoch, root = unpack(stream, BLOCK)
    require((slot, epoch, root.hex()) == (checkpoint["successor"], 674, checkpoint["commitment"]),
            "wrong first commitment")
    report = checked_replay(out, chain(db), MAGIC, signed=False, previous=SLOT, parent=PARENT,
                            check_paths=True)
    compare_window(report["epochs"], json.loads(SCAN.read_bytes()), checkpoint)
    report["ledgerStats"] = ledger_stats(out / "ledger.csv")
    control = json.loads(STOCK.read_bytes())
    require(report["ledgerStats"] == control["ledgerStats"], "ledger statistics differ from stock")
    require(report["transactionRootsSha256"] == control["paths"]["transactionRootsSha256"],
            "transaction roots differ from independent path scan")
    return report


def evidence(build, suite):
    record = dict(build=identity(build), inputs=build_inputs(build))
    prior = json.loads(RESULT.with_name("combined.json").read_bytes())["manifest"]["tools"]
    current = json.loads(suite.read_bytes())["tools"]
    require(all(record[k] == current[k] for k in record), "private suite used another build")
    require(record["inputs"] == prior["inputs"] and all(
        record["build"][k] == prior["build"][k] for k in ("candidate", "analyser", "analyserPlan")
    ), f"different combined candidate or observer: {record}")
    return dict(**record, suiteSha256=digest(suite))


FILES = {"traceSha256": "roots.bin", "snapshotsSha256": "roots.bin.ledger",
         "ledgerCsvSha256": "ledger.csv", "logSha256": "analyser.log"}


def validate_command(native, tools, *, count=COUNT, start=SLOT):
    cmd = native["command"]
    require(len(cmd) == 20 and Path(cmd[0]).name == "v2-analyser"
            and cmd[1] == "--config" and Path(cmd[2]).name == "mainnet-config.json"
            and cmd[3] == "--db" and Path(cmd[4]).name == "db"
            and cmd[5:10] == ["--in-mem", "--num-blocks-to-process", str(count),
                               "--benchmark-ledger-ops", "--out-file"]
            and Path(cmd[10]).name == "ledger.csv"
            and cmd[11:] == ["--analyse-from", str(start), "+RTS", "-N1", "-T", "-s", *RTS, "-RTS"],
            "wrong window or validation mode")
    require(native["networkMagic"] == MAGIC and native["exit"] == 0
            and native["configSha256"] == pins()["config/mainnet-config.json"]
            and native["analyserSha256"] == tools["build"]["analyser"], "wrong analyser run")


def validate(native, out, tools, *, count=COUNT, start=SLOT):
    validate_command(native, tools, count=count, start=start)
    require(all(digest(out / name) == native[k] for k, name in FILES.items()), "changed native files")
    log = (out / "analyser.log").read_text()
    require(" LedgerApply" in log and "LedgerReapply" not in log and "] Done" in log,
            "full validation did not finish")


def execute(work, build, config, tools, count, slot):
    out = work / "report"
    started = time.monotonic()
    native = analyse(build / "v2-analyser", work / "db", config, out, MAGIC, count, slot, rts=RTS)
    native.update(secondsIncludingHashes=round(time.monotonic() - started, 3),
                  childPeakKiB=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
                  logSha256=digest(out / "analyser.log"))
    validate(native, out, tools, count=count, start=slot)
    return native


def run(work, build, suite, config):
    out = work / "report"
    tools = evidence(build, suite)
    db = work / "db"
    scan(db)
    print("Original mainnet window verified. Starting LedgerApply.", flush=True)
    native = execute(work, build, config, tools, COUNT, SLOT)
    print("Full validation finished. Checking all paths and ledger inputs.", flush=True)
    check = independent(db, out)
    require(tools == evidence(build, suite), "build changed during replay")
    result = dict(checkpoint=SLOT, stateSha256=STATE, tools=tools, native=native, independent=check)
    raw = json.dumps(result, indent=2) + "\n"
    path = out / "window.json"
    path.write_text(raw)
    print(raw, end="")
    print("Mainnet diagnostic SHA-256", digest(path))


def recheck(db, out, pin, build, suite):
    path = out / "window.json"
    require(digest(path) == pin, "wrong diagnostic report")
    result = json.loads(path.read_bytes())
    require(result["checkpoint"] == SLOT and result["stateSha256"] == STATE, "wrong restore point")
    tools = evidence(build, suite)
    require(result["tools"] == tools, "changed build or private suite")
    validate(result["native"], out, tools)
    require(independent(db, out) == result["independent"], "independent report changed")
    print("Reproduced mainnet diagnostic", pin)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--cache", type=Path, help="verified local downloads/ and config/ inputs")
    parser.add_argument("--build", type=Path)
    parser.add_argument("--suite", type=Path)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--prepare", action="store_true", help="extract inputs and verify chain")
    actions.add_argument("--stock-csv", type=Path, help="check the upstream CSV with an existing DB")
    actions.add_argument("--paths", action="store_true", help="check transaction paths without a node")
    actions.add_argument("--run", action="store_true")
    actions.add_argument("--recheck", type=Path, help="downloaded report directory")
    parser.add_argument("--pin", help="independently retained window.json SHA-256")
    args = parser.parse_args()
    work = args.work.resolve()
    db = work / "db"
    if args.paths:
        proof = paths(db)
        require(proof == json.loads(STOCK.read_bytes())["paths"], "path transcript changed")
        print(json.dumps(proof, indent=2))
        return
    if args.stock_csv:
        with args.stock_csv.open(newline="") as ledger:
            scan(db, ledger)
        stats = ledger_stats(args.stock_csv)
        require(stats == json.loads(STOCK.read_bytes())["ledgerStats"], "stock observations changed")
        print(json.dumps(stats, indent=2))
        return
    if (args.run or args.recheck) and not (args.build and args.suite):
        parser.error("candidate checks require --build and --suite")
    if args.recheck:
        if not args.pin:
            parser.error("--recheck requires --pin")
        recheck(db, args.recheck, args.pin, args.build, args.suite)
        return
    config = prepare(work, args.build, args.cache)
    if args.prepare:
        print(json.dumps(scan(db), indent=2))
    else:
        run(work, args.build.resolve(), args.suite, config.resolve())


if __name__ == "__main__":
    main()
