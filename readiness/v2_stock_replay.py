"""Reproduce the 11.1.0 control on the untouched epoch 639 state."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import resource
from struct import Struct
import subprocess
import time

import zstandard

from archive import FIRST, END
from check_independent import require
from v2_import_replay import prepare_chunks
from v2_predecessor import EXPECTED, META, TABLES, TOOLS, check_config, inputs, stage
from v2_replay import (COLUMNS, COUNT, FINAL, ROOT, START, digest, historical,
                       observations, predecessor)
from v2_window import RTS, ledger_stats

DATA = ROOT / "results/qualification"
RESULT = DATA / "stock-history.json"
SOURCE = {"state": EXPECTED["original"], "meta": META, "tables": TABLES}
ROW = Struct(">6Q")


def compare(record, reports):
    run = record["run"]
    args = run["command"]
    config, = (line.split()[0] for line in (ROOT / "readiness/inputs.sha256").read_text().splitlines()
               if line.endswith("  config-11.1/mainnet-config.json"))
    require(record["snapshot"] == SOURCE and record["slot"] == START
            and record["tip"] == FINAL and record["version"] == "11.1.0" and record["config"] == config
            and record["binary"] == TOOLS["11.1.0"] and run["exit"] == 0,
            "wrong stock executable, exit status or source")
    require(len(args) == 20 and Path(args[0]).name == "db-analyser"
            and args[1] == "--config" and Path(args[2]).name == "mainnet-config.json"
            and args[3] == "--db" and Path(args[4]).name == "db"
            and args[5:10] == ["--in-mem", "--num-blocks-to-process", str(COUNT),
                               "--benchmark-ledger-ops", "--out-file"]
            and Path(args[10]).name == "ledger.csv"
            and args[11:] == ["--analyse-from", str(START), "+RTS", "-N1", "-T", "-s", *RTS, "-RTS"],
            "wrong stock range or validation mode")
    require(record["ledgerStats"] == reports["history"]["independent"]["ledgerStats"]
            and record["ledgerStats"]["blocks"] == COUNT, "stock and candidate observations differ")


def retained(record, reports):
    """Check the six deterministic columns even after the Actions archives expire."""
    compare(record, reports)
    log = DATA / "stock-history.log"
    require(digest(log) == record["logSha256"] and " LedgerApply" in log.read_text()
            and FINAL in log.read_text() and "] Done" in log.read_text(), "wrong control log")
    encoded = (DATA / "stock-history.bin.zst").read_bytes()
    require(zstandard.frame_content_size(encoded) == ROW.size * COUNT, "unexpected observation count")
    raw = zstandard.ZstdDecompressor().decompress(encoded, allow_extra_data=False)
    rows = ROW.iter_unpack(raw)
    previous = START
    steps = tx_bytes = 0
    epochs = reports["history"]["independent"]["epochs"]
    require([r["epoch"] for r in epochs] == list(range(FIRST, END)), "wrong control epochs")
    for epoch in epochs:
        size = txs = 0
        for i in range(epoch["blocks"]):
            slot, gap, width, count, volume, execution = next(rows)
            require(slot == previous + gap and gap > 0 and width > 0 and volume >= count
                    and (count or volume == execution == 0), "bad stock observation")
            if i == 0:
                require(slot == epoch["firstSlot"], "wrong first slot")
            previous = slot
            size += width
            txs += count
            tx_bytes += volume
            steps += execution
        require([previous, size, txs] == [epoch["lastSlot"], epoch["blockBytes"], epoch["transactions"]],
                "stock epoch differs")
    require(next(rows, None) is None and record["ledgerStats"] == dict(
        blocks=COUNT, executionSteps=steps, transactionBytes=tx_bytes,
        observationsSha256=sha256(raw).hexdigest()), "wrong retained observations")


def check_csv(db, csv):
    """Consume both streams in order and require every epoch's exact pinned tip and totals."""
    predecessor(db)
    expected = json.loads((DATA / "blocks.json").read_bytes())[2:]
    require([r["epoch"] for r in expected] == list(range(FIRST, END)), "wrong archive range")
    rows = []
    with csv.open(newline="") as stream:
        for e, header, key, ids, width in observations(
                stream, historical(db), START, columns=COLUMNS[:5] + COLUMNS[7:]):
            if not rows or rows[-1]["epoch"] != e:
                rows.append(dict(epoch=e, firstSlot=header[1], blocks=0, transactions=0, blockBytes=0))
            row = rows[-1]
            row.update(lastSlot=header[1], tip=key.hex())
            row["blocks"] += 1
            row["transactions"] += len(ids)
            row["blockBytes"] += width
    for row, pinned in zip(rows, expected, strict=True):
        require(all(pinned[k] == v for k, v in row.items()), "stock window differs at " + str(row["epoch"]))
    stats = ledger_stats(csv)
    require(rows[-1]["tip"] == FINAL and stats["blocks"] == COUNT, "incomplete stock run")
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, nargs="?")
    parser.add_argument("--cache", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--run", nargs=2, type=Path, metavar=("DB_ANALYSER", "CONFIG_DIRECTORY"))
    mode.add_argument("--recheck", action="store_true")
    args = parser.parse_args()
    record = json.loads(RESULT.read_bytes())
    retained(record, json.loads((DATA / "replay-evidence.json").read_bytes()))
    if not (args.run or args.recheck):
        print("Matched all 638,103 retained observations to the candidate and epoch totals")
        return
    if args.work is None:
        parser.error("a working directory is required for --run and --recheck")
    work = args.work.resolve()
    db = work / "db"
    csv = work / "ledger.csv"
    log = work / "analyser.log"
    snapshot = db / "ledger" / str(START)
    if args.run:
        binary, folder = args.run
        config = check_config(folder, True)
        require(digest(binary) == TOOLS["11.1.0"], "different stock release")
        work.mkdir()
        source = inputs(work, args.cache)
        stage(source, snapshot, "original")
        prepare_chunks(db, args.cache)
        cmd = [str(binary), "--config", str(config), "--db", str(db), "--in-mem",
               "--num-blocks-to-process", str(COUNT), "--benchmark-ledger-ops", "--out-file",
               str(csv), "--analyse-from", str(START), "+RTS", "-N1", "-T", "-s", *RTS, "-RTS"]
        started = time.monotonic()
        with log.open("xb") as f:
            subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, check=True)
        print("Stock elapsed seconds", round(time.monotonic() - started, 3),
              "peak child KiB", resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)
    require({name: digest(snapshot / name) for name in SOURCE} == SOURCE, "changed stock checkpoint")
    trace = log.read_text()
    require(" LedgerApply" in trace and "LedgerReapply" not in trace and "] Done" in trace,
            "analysis did not finish")
    measured = check_csv(db, csv)
    print(json.dumps(measured, indent=2))
    require(measured == record["ledgerStats"], "different stock measurements")


if __name__ == "__main__":
    main()
