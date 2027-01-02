"""Thirty-epoch full-validation diagnostic. This import cannot issue a native preparation receipt."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from itertools import islice
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from archive import FIRST, END, first_chunk
from check_independent import require
from pair_input import MAGIC
from v2_predecessor import (RESULT, check_config, check_views, control, immutable, inputs, stage)
from v2_replay import (COUNT, START, checked_replay, check_mainnet, digest, historical,
                       predecessor)
from v2_window import evidence, execute, ledger_stats, validate


def reference():
    return json.loads(RESULT.read_bytes())


def prepare_chunks(db, cache):
    (db / "immutable").mkdir()

    def fetch(n):
        immutable(db, n, cache)

    chunks = range(first_chunk(FIRST) - 4, first_chunk(END))
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i, _ in enumerate(pool.map(fetch, chunks), 1):
            if i % 100 == 0 or i == len(chunks):
                print("Verified immutable archives", i, "/", len(chunks), flush=True)
    predecessor(db)


def prepare(work, cache):
    work.mkdir()
    original = inputs(work, cache)
    db = work / "db"
    snap = db / "ledger" / str(START)
    converted = stage(original, snap)
    require(converted == reference()["projected"], "different import")
    require(check_views((original / "state").read_bytes(), (snap / "state").read_bytes())
            == reference()["views"], "different distributions after import")
    prepare_chunks(db, cache)


def check_source(db):
    predecessor(db)
    source = db / "ledger" / str(START)
    expected = reference()["projected"]
    require(digest(source / "state") == expected["stateSha256"]
            and digest(source / "tables") == expected["tablesSha256"]
            and json.loads((source / "meta").read_bytes()) == dict(
                backend="utxohd-mem", checksum=expected["checksum"], tablesCodecVersion=1),
            "changed converted checkpoint")


def independent(db, out):
    check_source(db)
    # Compare the same six columns on the same 1,066 blocks to BOTH stock versions.
    with (out / "ledger.csv").open("rb") as ledger, NamedTemporaryFile() as partial:
        partial.writelines(islice(ledger, 1067))
        partial.flush()
        require(control(db, Path(partial.name), legacy=False) == reference()["matched"],
                "stock prefix differs")
    report = checked_replay(out, historical(db), MAGIC, signed=False, previous=START)
    check_mainnet(report)
    rows = report["epochs"]
    require(rows[0]["current"] == reference()["views"]["forecast"]["root"], "initial forecast")
    for a, b in zip(rows, rows[1:]):
        require(a["ledger"]["forecast"] == b["ledger"]["current"],
                "snapshot failed to promote at " + str(b["epoch"]))
    return dict(**report, ledgerStats=ledger_stats(out / "ledger.csv"))


def check_record(record, out, tools):
    require(record["source"] == "converted-639" and record["checkpoint"] == START
            and record["tools"] == tools and record["predecessorSha256"] == digest(RESULT),
            "wrong import or candidate")
    validate(record["native"], out, tools, count=COUNT, start=START)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--suite", type=Path, required=True)
    parser.add_argument("--cache", type=Path, help="optional complete start.tar.zst and downloads/")
    parser.add_argument("--recheck", type=Path, help="downloaded transcript directory")
    parser.add_argument("--pin", help="independently retained import.json digest")
    args = parser.parse_args()
    work = args.work.resolve()
    build = args.build.resolve()
    tools = evidence(build, args.suite)
    db = work / "db"
    if args.recheck:
        out = args.recheck
        path = out / "import.json"
        require(digest(path) == args.pin, "changed report")
        report = json.loads(path.read_bytes())
        check_record(report, out, tools)
        require(report["independent"] == independent(db, out), "different historical observations")
        print("Reconstructed converted-checkpoint replay", args.pin)
        return

    config = check_config(build / "node/configuration/cardano", False)
    prepare(work, args.cache)
    check_source(db)
    print("Starting full LedgerApply from converted checkpoint", START, flush=True)
    native = execute(work, build, config, tools, COUNT, START)
    out = work / "report"
    print("Native validation finished. Reconstructing all 60 distributions.", flush=True)
    result = independent(db, out)
    data = dict(source="converted-639", checkpoint=START, predecessorSha256=digest(RESULT),
                tools=tools, native=native, independent=result)
    check_record(data, out, evidence(build, args.suite))
    path = out / "import.json"
    path.write_text(json.dumps(data, indent=2) + "\n")
    print(path.read_text(), end="")
    print("Converted-checkpoint report SHA-256", digest(path))


if __name__ == "__main__":
    main()
