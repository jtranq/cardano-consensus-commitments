"""Cross-check retained replay receipts and optionally reconstruct the original Actions archives."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

import archive
from check_independent import require
from fixtures import CLOUD, fetch
import v2_candidate as candidate
import v2_import_replay as historical
import v2_replay as replay
import v2_window as window

DATA = replay.ROOT / "results/qualification"
RECORD = DATA / "replay-evidence.json"
ARCHIVES = ("v2-public-evidence", "v2-activation", "v2-mainnet-window", "v2-import-replay")


def check_maps(report):
    require(report["signed"] is False, "historical digests cannot be signed")
    rows = report["epochs"]
    for row in rows:
        ledger = row["ledger"]
        for role, count, amount in (("current", "pools", "activeStake"),
                                    ("forecast", "forecastPools", "forecastStake")):
            snap = ledger[role]
            require(snap["included"] == row[count] and snap["stake"] == row[amount]
                    and snap["registrations"] >= snap["included"] > snap["zero"] >= 0,
                    "inconsistent credential summary")
        require(row["poolsWithoutBlocks"] == row["pools"] - row["issuerPools"] >= 0,
                "issuer coverage")
    for a, b in zip(rows, rows[1:]):
        require(a["forecast"] == b["current"] and a["ledger"]["forecast"] == b["ledger"]["current"],
                "changed forecast or credential promotion")
    require(report["ledgerStats"]["blocks"] == sum(r["blocks"] for r in rows), "ledger count")


def check(record):
    require(record["conclusion"] == "success" and re.fullmatch(
        r"https://github.com/jtranq/cardano-consensus-commitments/actions/runs/\d+/job/\d+", record["job"]),
        "missing successful source job")
    require(tuple(a["name"] for a in record["archives"]) == ARCHIVES, "incomplete archive set")
    require(len({a["id"] for a in record["archives"]}) == len(ARCHIVES)
            and all(re.fullmatch(r"sha256:[0-9a-f]{64}", a["digest"]) and a["size_in_bytes"] > 0
                    for a in record["archives"]), "invalid archive identities")
    prior = json.loads((DATA / "combined.json").read_bytes())
    candidate.check(prior)
    tools = record["window"]["tools"]
    require(tools == record["history"]["tools"] and tools["suiteSha256"] == record["suiteSha256"]
            and all(tools[key] == prior["manifest"]["tools"][key] for key in ("build", "inputs")),
            "different executable, analyser, input receipts or private suite")
    for name, count, slot in (("window", window.COUNT, window.SLOT), ("history", replay.COUNT, replay.START)):
        item = record[name]
        require(sha256(candidate.encoded(item)).hexdigest() == record["reports"][name],
                "different " + name + " report")
        require(item["checkpoint"] == slot, "different starting slot")
        window.validate_command(item["native"], tools, count=count, start=slot)
        check_maps(item["independent"])
    short = record["window"]
    require(short["stateSha256"] == window.STATE, "different native state")
    trial = short["independent"]
    window.compare_window(trial["epochs"], json.loads(window.SCAN.read_bytes()),
                          json.loads(window.RESULT.read_bytes()))
    control = json.loads(window.STOCK.read_bytes())
    require(trial["ledgerStats"] == control["ledgerStats"]
            and trial["transactionRootsSha256"] == control["paths"]["transactionRootsSha256"],
            "different stock control or transaction roots")
    full = record["history"]
    require(full["source"] == "converted-639" and full["predecessorSha256"] == replay.digest(historical.RESULT),
            "wrong predecessor provenance")
    replay.check_mainnet(full["independent"])


def reprocess(record, downloads, work):
    """Use only the four published archives, the repository and pinned public fixture bytes."""
    check(record)
    candidate.unpack(record["archives"], downloads, work)
    suite, activation, short, full = (work / name for name in ARCHIVES)
    signed = candidate.verify_suite(suite, record["suiteSha256"])
    tools = record["window"]["tools"]
    require(all(signed["tools"][k] == tools[k] for k in ("build", "inputs")), "private suite tools")
    activation_result = candidate.activation_report(activation, suite / "suite.json")
    require(candidate.encoded(activation_result) == (activation / "summary.json").read_bytes(),
            "activation archive changed")
    for label, folder, filename in (("window", short, "window.json"), ("history", full, "import.json")):
        require((folder / filename).read_bytes() == candidate.encoded(record[label]), "changed report")
    window.validate(record["window"]["native"], short, tools)
    db = work / "short-db"
    (db / "immutable").mkdir(parents=True)
    pins = window.pins()
    for n in range(window.FIRST, window.STOP + 1):
        name = f"{n:05}.tar.zst"
        path = work / "downloads" / name
        fetch(CLOUD + "/" + name, path, pins["downloads/" + name])
        for suffix, data in archive.unpack(path, n).items():
            (db / f"immutable/{n:05}.{suffix}").write_bytes(data)
    window.scan(db)
    require(window.independent(db, short) == record["window"]["independent"], "window differs")
    print("Reconstructed the native window and all transaction paths", flush=True)
    subprocess.run(["zstd", "-d", full / "roots.bin.ledger.zst"], check=True)
    historical.check_record(record["history"], full, tools)
    fresh = work / "historical-inputs"
    historical.prepare(fresh, None)
    require(historical.independent(fresh / "db", full) == record["history"]["independent"],
            "historical replay differs")
    print("Reconstructed all 30 historical epochs from the published evidence", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zips", type=Path, help="original four Actions zip archives")
    args = parser.parse_args()
    data = json.loads(RECORD.read_bytes())
    check(data)
    print("Matched the combined node, observer and both replay records", flush=True)
    if args.zips:
        with TemporaryDirectory() as tmp:
            reprocess(data, args.zips, Path(tmp))
