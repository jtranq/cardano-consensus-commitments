"""Full DB Analyser validation with an out-of-band v2 commitment transcript."""

import argparse
import csv
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import shutil
from struct import Struct
import subprocess

from archive import FIRST, END, RECORD, blocks, decode, first_chunk
from check_independent import require
from election import Distribution, combine, consensus
import independent_v2 as other
from pair_input import MAGIC
from qualification_host import boundary, check_coverage, verify
from replay_mainnet import FINAL, INITIAL, START

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results/readiness"
BLOCK = Struct(">QQ32s")
TABLE = Struct(">QQ")
ROW = Struct(">28sQ32s")
COUNT = 638103
ORDER = "91afd4df5bcb302e90922c71b8a130aa5d7902b868388fc31c6e4097a50a5c3e"
PIN = "f6713f56e39358573961ee1f349ac0863e3b05a014a2775679fd3f4e12a21dad"


def digest(path):
    with path.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


def unpack(stream, layout):
    data = stream.read(layout.size)
    require(len(data) == layout.size, "truncated observer record")
    return layout.unpack(data)


def distribution(stream):
    size, denominator = unpack(stream, TABLE)
    rows = {}
    previous = None
    for _ in range(size):
        key, amount, vrf = unpack(stream, ROW)
        require(previous is None or key > previous, "pool order or duplicate")
        rows[key] = amount, vrf
        previous = key
    tree = other.Tree(rows)
    require(max(1, tree.total) == denominator, "wrong ledger denominator")
    ref = Distribution((p, n, k) for p, (n, k) in rows.items())
    require(tree.root == ref.root, "distribution disagreement")
    return tree


def compare(stream, chain, magic, *, signed):
    """Read each source once. The caller supplies independently decoded blocks."""
    epochs = []
    order = sha256()
    previous = None
    last = -1
    height = None
    if not signed:
        previous = bytes.fromhex(INITIAL)
    for e, header, key, ids, width in chain:
        slot, epoch, root = unpack(stream, BLOCK)
        require(slot > last and (slot, epoch) == (header[1], e), "observer slot or epoch")
        require(header[2] == previous and (height is None or header[0] == height + 1),
                "disconnected chain")
        require(len(header) == (11 if signed else 10), "unexpected wire version")
        previous, last, height = key, slot, header[0]
        if not epochs or epoch != row["epoch"]:
            active = distribution(stream)
            future = distribution(stream)
            if epochs:
                require(epoch == row["epoch"] + 1 and active.root.hex() == row["forecast"],
                        "forecast failed to promote")
                row["rootSequenceSha256"] = sequence.hexdigest()
            sequence = sha256()
            pair = other.elections(epoch, active.root, future.root)
            require(pair == consensus(epoch, active.root, future.root), "state disagreement")
            row = dict(epoch=epoch, firstSlot=slot, blocks=0, transactions=0, blockBytes=0,
                       pools=active.size, activeStake=active.total, current=active.root.hex(),
                       forecast=future.root.hex(), forecastPools=future.size,
                       forecastStake=future.total)
            epochs.append(row)
        tx, _ = other.transactions(ids)
        expected = other.commitment(magic, slot, epoch, tx, pair)
        require(root == expected == combine(magic, slot, epoch, tx, pair),
                f"v2 digest mismatch at {slot}")
        require(not signed or root == header[10], "private signed root differs")
        sequence.update(root)
        order.update(RECORD.pack(slot, epoch, len(ids)))
        row["blocks"] += 1
        row["transactions"] += len(ids)
        row["blockBytes"] += width
        row.update(tip=key.hex(), lastSlot=slot)
    require(epochs and not stream.read(1), "missing blocks or extra transcript")
    row["rootSequenceSha256"] = sequence.hexdigest()
    return dict(epochs=epochs, order=order.hexdigest(), signed=signed)


def historical(db):
    immutable = db / "immutable"
    for epoch in range(FIRST, END):
        for n in range(first_chunk(epoch), first_chunk(epoch + 1)):
            data = (immutable / f"{n:05}.chunk").read_bytes()
            index = (immutable / f"{n:05}.secondary").read_bytes()
            for record in blocks(data, index, n):
                yield epoch, *record


def check_mainnet(report):
    require(not report["signed"] and report["order"] == ORDER, "wrong historical input order")
    rows = report["epochs"]
    require([r["epoch"] for r in rows] == list(range(640, 670))
            and sum(r["blocks"] for r in rows) == COUNT and rows[-1]["tip"] == FINAL,
            "incomplete historical window")
    require(all(a["forecast"] == b["current"] for a, b in zip(rows, rows[1:])),
            "disconnected report")
    data = json.loads((RESULTS / "v2/summary.json").read_text())
    require(rows[0]["current"] == data["mainnet"]["distributions"]["640"]["root"],
            "first distribution differs from credential audit")
    handoffs = json.loads((RESULTS.parent / "qualification/handoffs.json").read_text())
    for sample in handoffs:
        epoch = sample["epoch"]
        expected = sample["proofs"]["roots"]
        if epoch == END:
            require(rows[-1]["forecast"] == expected[0], "final forecast failed to promote")
        else:
            actual = rows[epoch - FIRST]
            require([actual["current"], actual["forecast"]] == expected,
                    "credential audit disagrees with ledger replay")
    with (RESULTS / "0-on.csv").open() as f:
        for row, reference in zip(rows, csv.DictReader(f), strict=True):
            for field in ("epoch", "firstSlot", "lastSlot", "tip", "blocks", "transactions",
                          "blockBytes", "activeStake", "pools"):
                require(str(row[field]) == reference[field], "historical mismatch in " + field)


def analyse(binary, db, config, out, magic, count, start=None):
    out.mkdir()
    trace = out / "roots.bin"
    args = [str(binary), "--config", str(config), "--db", str(db), "--in-mem",
            "--num-blocks-to-process", str(count), "--benchmark-ledger-ops",
            "--out-file", str(out / "ledger.csv")]
    if start is not None:
        args += ["--analyse-from", str(start)]
    args += ["+RTS", "-N1", "-T", "-s", "-RTS"]
    env = dict(os.environ, V2_TRACE=str(trace), V2_DOMAIN=str(magic))
    with (out / "analyser.log").open("xb") as log:
        status = subprocess.run(args, env=env, stdout=log, stderr=subprocess.STDOUT)
    if status.returncode:
        with (out / "analyser.log").open("rb") as log:
            log.seek(max(0, log.seek(0, 2) - 1500))
            raise RuntimeError(log.read().decode(errors="replace"))
    return dict(command=args, networkMagic=magic, exit=status.returncode,
                traceSha256=digest(trace), configSha256=digest(config),
                analyserSha256=digest(binary), ledgerCsvSha256=digest(out / "ledger.csv"))


def private(binary, root, out, chain, magic, length):
    """Use only the immutable prefix. No volatile data or previous ledger snapshots."""
    db = root / "fresh"
    db.mkdir()
    shutil.copytree(root / "long/db/immutable", db / "immutable")
    for part in ("ledger", "volatile"):
        (db / part).mkdir()

    def prefix():
        from election_trial import decode_block

        for raw in chain:
            header, key, ids = decode_block(raw)
            yield header[1] // length, header, key, ids, len(raw)
            if header[1] >= length:
                return

    entries = list(prefix())
    require(entries[0][0] == 0 and entries[-1][0] == 1, "missing private boundary")
    run = analyse(binary, db, root / "config.json", out, magic, len(entries))
    with (out / "roots.bin").open("rb") as f:
        record = compare(f, entries, magic, signed=True)
    (out / "private.json").write_text(json.dumps(dict(run=run, result=record), indent=2) + "\n")
    print("Full private ledger replay", len(entries), "signed blocks through epoch 1", flush=True)
    return len(entries)


def run_mainnet(build, db, config, output):
    verify([boundary()], replay=True)
    require(digest(ROOT / "devnet/v2/Commitment.hs") == PIN, "changed candidate")
    state = db / "ledger" / str(START)
    require(digest(state / "state") == other.STATE, "changed starting snapshot")
    identities = {name: digest(build / name) for name in
                  ("honest", "honest.plan.json", "v2-analyser", "v2-analyser.plan.json")}
    snapshots = {name: digest(state / name) for name in ("state", "tables", "meta")}
    before = boundary()
    verify([before], replay=True)
    record = analyse(build / "v2-analyser", db, config, output / "analysis", MAGIC, COUNT, START)
    after = boundary()
    require(all(digest(build / p) == h for p, h in identities.items()), "changed executable or plan")
    record.update(before=before, after=after, build=identities, snapshot=snapshots, source=PIN,
                  observer=digest(ROOT / "readiness/v2-replay.patch"))
    (output / "run.json").write_text(json.dumps(record, indent=2) + "\n")


def report_mainnet(output, db):
    record = json.loads((output / "run.json").read_text())
    events = [json.loads(line) for line in (output / "monitor.jsonl").read_text().splitlines()]
    host = check_coverage(events, [(record["before"], record["after"])], True)
    folder = output / "analysis"
    require(record["exit"] == 0 and record["networkMagic"] == MAGIC and record["source"] == PIN
            and record["observer"] == digest(ROOT / "readiness/v2-replay.patch")
            and record["snapshot"]["state"] == other.STATE
            and record["analyserSha256"] == record["build"]["v2-analyser"]
            and record["traceSha256"] == digest(folder / "roots.bin")
            and record["ledgerCsvSha256"] == digest(folder / "ledger.csv"), "changed run")
    with (folder / "roots.bin").open("rb") as f:
        result = compare(f, historical(db), MAGIC, signed=False)
    check_mainnet(result)
    result.update(host=host, runSha256=digest(output / "run.json"))
    text = json.dumps(result, indent=2) + "\n"
    path = output / "summary.json"
    if path.exists():
        require(path.read_text() == text, "changed replay report")
    else:
        path.write_text(text)
    print("Validated 638,103 historical Conway blocks. V2 digests are hypothetical.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("db", type=Path)
    parser.add_argument("--run", nargs=2, type=Path, metavar=("BUILD", "CONFIG"))
    args = parser.parse_args()
    if args.run:
        build, config = args.run
        run_mainnet(build.resolve(), args.db.resolve(), config.resolve(), args.output.resolve())
    else:
        report_mainnet(args.output, args.db)
