"""Full DB Analyser validation with an out-of-band v2 commitment transcript."""

import argparse
import csv
from hashlib import blake2b, file_digest, sha256
import json
import os
from pathlib import Path
import shutil
from struct import Struct
import subprocess

from archive import FIRST, END, RECORD, blocks, decode, first_chunk
from check_independent import pools, require, tx_cases
from independent_ledger import boundary as derive_ledger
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
OBSERVER_PIN = "e6cfca861f76a5c8c8a8f982458e5a06a0187a4fa09beb25137c7d20dfcae878"
CODEC = "4131957b2b84a669abecb1fdd56250b53cae422851726d82b25844359e6d27a4"
CODEC_PATH = "ledger/libs/cardano-protocol/src/Cardano/Protocol/Praos/BlockHeader.hs"
MODULE_PATH = ("consensus/ouroboros-consensus-cardano/src/shelley/"
               "Ouroboros/Consensus/Shelley/Ledger/Commitment.hs")


def digest(path):
    with path.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


def input_record(identities, *, analyser=True):
    receipts = {}
    for name in (("honest", "v2-analyser") if analyser else ("honest",)):
        plan = name + ".plan.json"
        module = PIN if name == "honest" else OBSERVER_PIN
        expected = [(CODEC, CODEC_PATH), (module, MODULE_PATH),
                    (identities[name], name), (identities[plan], plan)]
        data = "".join(f"{key}  {path}\n" for key, path in expected).encode()
        receipts[name] = sha256(data).hexdigest()
    return dict(codec=CODEC, commitment=PIN, observerModule=OBSERVER_PIN if analyser else None,
                receipts=receipts)


def build_inputs(build, *, analyser=True):
    """Check source identities recorded at link time, before the build restores its overlays."""
    require(digest(ROOT / "devnet/v2/Commitment.hs") == PIN, "changed commitment module")
    tools = ("honest", "v2-analyser") if analyser else ("honest",)
    ids = {name + suffix: digest(build / (name + suffix))
           for name in tools for suffix in ("", ".plan.json")}
    report = input_record(ids, analyser=analyser)
    for name in tools:
        require(digest(build / (name + ".inputs")) == report["receipts"][name],
                f"{name}: different decoder, commitment, executable or plan")
    return report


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
    return tree, rows


COLUMNS = [
    "slot", "slotGap", "totalTime", "mut", "gc", "tableReadTime", "mut_tableRead",
    "majGcCount", "minGcCount", "allocatedBytes", "mut_forecast", "mut_headerTick",
    "mut_headerApply", "mut_blockTick", "mut_blockApply", "blockBytes", "...era-specific stats",
]


def observations(stream, chain, previous, *, columns=COLUMNS):
    """Join the pinned analyser's tab-separated Conway output to original disk blocks."""
    reader = csv.reader(stream, delimiter="\t")
    require(next(reader, None) == columns, "unexpected ledger CSV columns")
    for row, item in zip(reader, chain, strict=True):
        _, header, _, ids, width = item
        slot = header[1]
        # The last heading stands for tx count, serialized tx bytes and execution steps.
        require(len(row) == len(columns) + 2, "missing or extra ledger data")
        fields = list(map(int, row))
        # DBAnalyser.slotCount returns the slot itself at Origin.
        gap = slot if previous is None else slot - previous
        observed = fields[:2] + fields[-4:-2]
        expected = [slot, gap, width, len(ids)]
        require(observed == expected,
                f"ledger CSV slot, gap, bytes and transactions {observed} differ from {expected}")
        require(fields[-2] >= len(ids) and fields[-1] >= 0
                and (ids or fields[-2:] == [0, 0]), "invalid Conway statistics")
        previous = slot
        yield item


def checked_replay(folder, chain, magic, *, signed, previous, parent=INITIAL, check_paths=False):
    with (
        (folder / "ledger.csv").open(newline="") as ledger,
        (folder / "roots.bin").open("rb") as f,
        (folder / "roots.bin.ledger").open("rb") as snapshots,
    ):
        return compare(f, observations(ledger, chain, previous), magic,
                       signed=signed, snapshots=snapshots, parent=parent, check_paths=check_paths)


def compare(stream, chain, magic, *, signed, snapshots=None, parent=INITIAL, check_paths=False):
    """Read each source once. The caller supplies independently decoded blocks."""
    def finish():
        row.update(rootSequenceSha256=sequence.hexdigest(), issuerSha256=issuer_order.hexdigest(),
                   issuerPools=len(issuers), poolsWithoutBlocks=active.size - len(issuers))
        if not signed:
            row["orderSha256"] = epoch_order.hexdigest()

    epochs = []
    order = sha256()
    transaction_roots = sha256()
    previous = None
    last = -1
    height = None
    if not signed:
        previous = bytes.fromhex(parent)
    for e, header, key, ids, width in chain:
        slot, epoch, root = unpack(stream, BLOCK)
        require(slot > last and (slot, epoch) == (header[1], e), "observer slot or epoch")
        require(header[2] == previous and (height is None or header[0] == height + 1),
                "disconnected chain")
        require(len(header) == (11 if signed else 10), "unexpected wire version")
        previous, last, height = key, slot, header[0]
        if not epochs or epoch != row["epoch"]:
            if epochs:
                finish()
            active, current_rows = distribution(stream)
            future, next_rows = distribution(stream)
            if epochs:
                require(epoch == row["epoch"] + 1 and active.root.hex() == row["forecast"],
                        "forecast failed to promote")
            sequence, epoch_order, issuer_order, issuers = sha256(), sha256(), sha256(), set()
            pair = other.elections(epoch, active.root, future.root)
            require(pair == consensus(epoch, active.root, future.root), "state disagreement")
            row = dict(epoch=epoch, firstSlot=slot, blocks=0, transactions=0, blockBytes=0,
                       pools=active.size, activeStake=active.total, current=active.root.hex(),
                       forecast=future.root.hex(), forecastPools=future.size,
                       forecastStake=future.total)
            # The legacy transcript unit test has no native snapshots. Every
            # invocation of checked_replay supplies both serialized ledger views.
            if snapshots is not None:
                derived, info = derive_ledger(snapshots, slot, epoch)
                require(derived == [current_rows, next_rows],
                        f"independent credential sums disagree at epoch {epoch}")
                context = magic, slot, epoch, root
                info["proofs"] = pools(derived, context, other.transactions(ids)[0])
                row["ledger"] = info
            epochs.append(row)
        # Issuer coverage describes the full map comparison above. It must
        # never determine which pool rows get checked at the boundary.
        pool = blake2b(other.width(header[3]), digest_size=28).digest()
        vrf = blake2b(other.width(header[4]), digest_size=32).digest()
        require(pool in current_rows and current_rows[pool][0] > 0 and current_rows[pool][1] == vrf,
                f"wrong active issuer at {slot}")
        issuers.add(pool)
        issuer_order.update(pool + vrf)
        if check_paths:
            proofs = tx_cases(ids, context=(magic, slot, epoch, root), state=pair)
            tx = bytes.fromhex(proofs["root"])
            transaction_roots.update(tx)
            counts = row.setdefault("paths", dict(valid=0, rejected=0))
            for name in counts:
                counts[name] += proofs[name]
        else:
            tx, _ = other.transactions(ids)
        expected = other.commitment(magic, slot, epoch, tx, pair)
        require(root == expected == combine(magic, slot, epoch, tx, pair),
                f"v2 digest mismatch at {slot}")
        require(not signed or root == header[10], "private signed root differs")
        sequence.update(root)
        position = RECORD.pack(slot, epoch, len(ids))
        order.update(position)
        epoch_order.update(position)
        row["blocks"] += 1
        row["transactions"] += len(ids)
        row["blockBytes"] += width
        row.update(tip=key.hex(), lastSlot=slot)
    require(epochs and not stream.read(1), "missing blocks or extra transcript")
    require(snapshots is None or not snapshots.read(1), "extra ledger snapshot")
    finish()
    result = dict(epochs=epochs, order=order.hexdigest(), signed=signed)
    if check_paths:
        result["transactionRootsSha256"] = transaction_roots.hexdigest()
    return result


def historical(db):
    immutable = db / "immutable"
    for epoch in range(FIRST, END):
        for n in range(first_chunk(epoch), first_chunk(epoch + 1)):
            data = (immutable / f"{n:05}.chunk").read_bytes()
            index = (immutable / f"{n:05}.secondary").read_bytes()
            for record in blocks(data, index, n):
                yield epoch, *record


def check_reconstruction(rows, tables, blocks):
    """Compare native observer output with the separate historical block scan."""
    require([b["epoch"] for b in blocks] == list(range(FIRST - 2, END)),
            "incomplete registration and block window")
    for e, row, table, block in zip(range(FIRST, END), rows, tables, blocks[2:], strict=True):
        require(e == row["epoch"] == table["epoch"] == block["epoch"],
                "reordered historical evidence")
        require(all(row[k] == table[k] for k in ("current", "forecast", "pools", "issuerPools", "issuerSha256")),
                f"reconstructed distribution differs at {e}")
        require(all(row[k] == block[k] for k in ("orderSha256", "rootSequenceSha256", "issuerSha256")),
                f"historical sequence differs at {e}")


def check_mainnet(report):
    require(not report["signed"] and report["order"] == ORDER, "wrong historical input order")
    rows = report["epochs"]
    require([r["epoch"] for r in rows] == list(range(640, 670))
            and sum(r["blocks"] for r in rows) == COUNT and rows[-1]["tip"] == FINAL,
            "incomplete historical window")
    require(all(a["forecast"] == b["current"] for a, b in zip(rows, rows[1:])),
            "disconnected report")
    for r in rows:
        proof = r["ledger"]["proofs"]
        require(r["issuerPools"] + r["poolsWithoutBlocks"] == r["pools"]
                and proof["roots"] == [r["current"], r["forecast"]]
                and proof["valid"] == r["pools"] + r["forecastPools"]
                and proof["rejected"] == 7 * proof["valid"], "incomplete pool coverage")
    evidence = RESULTS.parent / "qualification"
    check_reconstruction(rows, json.loads((evidence / "distributions.json").read_bytes()),
                         json.loads((evidence / "blocks.json").read_bytes()))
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


def native_files(db, slot):
    folder = db / "ledger" / f"{slot}_db-analyser"
    # The store-ledger command may save the last good tip on a validation error.
    # Require the requested slot and retain every table and metadata file.
    require((folder / "state").is_file() and (folder / "meta").is_file(),
            f"missing native snapshot for slot {slot}")
    return {str(p.relative_to(folder)): digest(p) for p in sorted(folder.rglob("*")) if p.is_file()}


def predecessor(db):
    n = first_chunk(FIRST) - 1
    immutable = db / "immutable"
    data = (immutable / f"{n:05}.chunk").read_bytes()
    index = (immutable / f"{n:05}.secondary").read_bytes()
    last = None
    for header, key, _, _ in blocks(data, index, n):
        last = header[1], key.hex()
    require(last == (START, INITIAL), "changed immutable predecessor")


def prepare(binary, db, config, out, slot):
    ledger = db / "ledger"
    ledger.mkdir(exist_ok=True)
    require(not any(ledger.iterdir()), "prepare in a disposable DB with an empty ledger directory")
    out.mkdir()
    args = [str(binary), "--config", str(config), "--db", str(db), "--in-mem",
            "--store-ledger", str(slot), "--full-ledger-validation", "+RTS", "-N1", "-T", "-RTS"]
    identity = digest(binary), digest(config)
    with (out / "prepare.log").open("xb") as log:
        subprocess.run(args, stdout=log, stderr=subprocess.STDOUT, check=True)
    require(identity == (digest(binary), digest(config)), "changed analyser or configuration")
    record = dict(slot=slot, command=args, analyserSha256=identity[0], configSha256=identity[1],
                  files=native_files(db, slot), logSha256=digest(out / "prepare.log"))
    (out / "native.json").write_text(json.dumps(record, indent=2) + "\n")
    return record


def analyse(binary, db, config, out, magic, count, start=None, *, rts=()):
    out.mkdir()
    trace = out / "roots.bin"
    args = [str(binary), "--config", str(config), "--db", str(db), "--in-mem",
            "--num-blocks-to-process", str(count), "--benchmark-ledger-ops",
            "--out-file", str(out / "ledger.csv")]
    if start is not None:
        args += ["--analyse-from", str(start)]
    args += ["+RTS", "-N1", "-T", "-s", *rts, "-RTS"]
    env = dict(os.environ, V2_TRACE=str(trace), V2_DOMAIN=str(magic))
    with (out / "analyser.log").open("xb") as log:
        status = subprocess.run(args, env=env, stdout=log, stderr=subprocess.STDOUT)
    if status.returncode:
        with (out / "analyser.log").open("rb") as log:
            log.seek(max(0, log.seek(0, 2) - 1500))
            raise RuntimeError(log.read().decode(errors="replace"))
    return dict(command=args, networkMagic=magic, exit=status.returncode,
                traceSha256=digest(trace), configSha256=digest(config),
                snapshotsSha256=digest(out / "roots.bin.ledger"),
                analyserSha256=digest(binary), ledgerCsvSha256=digest(out / "ledger.csv"))


def check_restored_snapshots(out, last):
    """Compare the entire final set and mark payloads, including every credential."""
    size = 32 + sum(last["ledger"][role]["bytes"] for role in ("current", "forecast"))
    with (out / "roots.bin.ledger").open("rb") as cold:
        cold.seek(-size, 2)
        expected = file_digest(cold, "sha256").hexdigest()
    require(digest(out / "resume/roots.bin.ledger") == expected,
            "different resumed ledger snapshots")


PRIVATE_FILES = (
    "private.json", "roots.bin", "roots.bin.ledger", "ledger.csv",
    "resume/roots.bin", "resume/roots.bin.ledger", "resume/ledger.csv",
    "prepare/native.json", "prepare/prepare.log",
)


def private_prefix(chain, length):
    from election_trial import decode_block

    entries = []
    for raw in chain:
        header, key, ids = decode_block(raw)
        entries.append((header[1] // length, header, key, ids, len(raw)))
        if header[1] >= length:
            break
    require(len(entries) >= 2 and entries[0][0] == 0 and entries[-1][0] == 1,
            "missing private boundary")
    return entries


def recheck_private(path, chain, magic, length, analyser):
    """Check retained native inputs against the signed prefix after either workload."""
    entries = private_prefix(chain, length)
    receipt = json.loads((path / "private.json").read_bytes())
    result = checked_replay(path, entries, magic, signed=True, previous=None)
    with (path / "resume/ledger.csv").open(newline="") as stream:
        list(observations(stream, entries[-1:], entries[-2][1][1]))
    require(receipt["result"] == result
            and receipt["native"] == json.loads((path / "prepare/native.json").read_bytes())
            and receipt["native"]["slot"] == entries[-2][1][1]
            and receipt["native"]["logSha256"] == digest(path / "prepare/prepare.log")
            and receipt["native"]["analyserSha256"] == analyser,
            "wrong private replay")
    for arm, directory in (("run", path), ("resumed", path / "resume")):
        r = receipt[arm]
        require(r["traceSha256"] == digest(directory / "roots.bin")
                and r["snapshotsSha256"] == digest(directory / "roots.bin.ledger")
                and r["ledgerCsvSha256"] == digest(directory / "ledger.csv")
                and r["analyserSha256"] == analyser
                and r["configSha256"] == receipt["native"]["configSha256"]
                and r["exit"] == 0 and r["networkMagic"] == magic, "wrong analyser")
    row = result["epochs"][-1]
    check_restored_snapshots(path, row)
    size = BLOCK.size + 2 * TABLE.size + ROW.size * (row["pools"] + row["forecastPools"])
    require((path / "resume/roots.bin").read_bytes() == (path / "roots.bin").read_bytes()[-size:],
            "different resumed boundary")
    return result


def private(binary, root, out, chain, magic, length, *, node="long"):
    """Use only the immutable prefix. No volatile data or previous ledger snapshots."""
    db = root / "fresh"
    db.mkdir()
    shutil.copytree(root / node / "db/immutable", db / "immutable")
    for part in ("ledger", "volatile"):
        (db / part).mkdir()

    entries = private_prefix(chain, length)
    run = analyse(binary, db, root / "config.json", out, magic, len(entries))
    record = checked_replay(out, entries, magic, signed=True, previous=None)
    # Restart exactly at the last epoch-zero block. Compare the first
    # epoch-one record including both full distributions to the cold run.
    slot = entries[-2][1][1]
    native_db = root / "native"
    native_db.mkdir()
    shutil.copytree(root / node / "db/immutable", native_db / "immutable")
    (native_db / "volatile").mkdir()
    prepared = prepare(binary, native_db, root / "config.json", out / "prepare", slot)
    resumed = analyse(binary, native_db, root / "config.json", out / "resume", magic, 1, slot)
    with (out / "resume/ledger.csv").open(newline="") as f:
        require(list(observations(f, entries[-1:], slot)) == entries[-1:], "wrong resumed row")
    last = record["epochs"][-1]
    check_restored_snapshots(out, last)
    size = BLOCK.size + TABLE.size * 2 + ROW.size * (last["pools"] + last["forecastPools"])
    tail = (out / "resume/roots.bin").read_bytes()
    require(len(tail) == size and tail == (out / "roots.bin").read_bytes()[-size:],
            "native checkpoint changed the first boundary or its distributions")
    payload = dict(run=run, result=record, native=prepared, resumed=resumed)
    (out / "private.json").write_text(json.dumps(payload, indent=2) + "\n")
    print("Full private ledger replay", len(entries), "signed blocks through epoch 1", flush=True)
    rows = [r["ledger"] for r in record["epochs"]]
    print("Independent replay", node, json.dumps(rows, separators=(",", ":")), flush=True)
    return len(entries)


def validate_commands(record):
    """Check validation mode and window, allowing retained files to move."""
    native = record["native"]["command"]
    scan = record["command"]
    for args in (native, scan):
        require(type(args) is list and len(args) > 5 and
                all(type(s) is str and s for s in args) and
                args[1] == "--config" and args[3] == "--db" and args[5] == "--in-mem",
                "unexpected replay command")
    require(native[6:] == ["--store-ledger", str(START), "--full-ledger-validation",
                           "+RTS", "-N1", "-T", "-RTS"], "wrong preparation mode or slot")
    require(len(scan) == 18 and scan[6:10] == ["--num-blocks-to-process", str(COUNT),
                                               "--benchmark-ledger-ops", "--out-file"]
            and Path(scan[10]).name == "ledger.csv"
            and scan[11:] == ["--analyse-from", str(START), "+RTS", "-N1", "-T", "-s", "-RTS"],
            "wrong analysis mode or range")


def run_mainnet(build, db, config, prep, output):
    verify([boundary()], replay=True)
    inputs = build_inputs(build)
    predecessor(db)
    native = json.loads((prep / "native.json").read_text())
    require(native["slot"] == START and native["files"] == native_files(db, START)
            and native["configSha256"] == digest(config)
            and native["analyserSha256"] == digest(build / "v2-analyser")
            and native["logSha256"] == digest(prep / "prepare.log")
            and "--full-ledger-validation" in native["command"], "invalid native preparation")
    identities = {name: digest(build / name) for name in
                  ("honest", "honest.plan.json", "v2-analyser", "v2-analyser.plan.json")}
    before = boundary()
    verify([before], replay=True)
    record = analyse(build / "v2-analyser", db, config, output / "analysis", MAGIC, COUNT, START)
    after = boundary()
    require(all(digest(build / p) == h for p, h in identities.items()), "changed executable or plan")
    require(build_inputs(build) == inputs, "changed build inputs")
    record.update(before=before, after=after, build=identities, native=native, source=PIN, inputs=inputs,
                  observer=digest(ROOT / "readiness/v2-replay.patch"),
                  analysisLogSha256=digest(output / "analysis/analyser.log"))
    validate_commands(record)
    (output / "run.json").write_text(json.dumps(record, indent=2) + "\n")


def verify_mainnet(output, db, record):
    """Recompute the report from frozen inputs without changing the evidence."""
    validate_commands(record)
    predecessor(db)
    events = [json.loads(line) for line in (output / "monitor.jsonl").read_text().splitlines()]
    host = check_coverage(events, [(record["before"], record["after"])], True)
    folder = output / "analysis"
    require(type(record["exit"]) is int and record["exit"] == 0 and record["networkMagic"] == MAGIC
            and record["source"] == PIN == digest(ROOT / "devnet/v2/Commitment.hs")
            and record["inputs"] == input_record(record["build"])
            and record["analysisLogSha256"] == digest(folder / "analyser.log")
            and record["observer"] == digest(ROOT / "readiness/v2-replay.patch")
            and record["native"]["slot"] == START
            and record["native"]["files"] == native_files(db, START)
            and record["native"]["analyserSha256"] == record["analyserSha256"]
            and record["native"]["configSha256"] == record["configSha256"]
            and record["analyserSha256"] == record["build"]["v2-analyser"]
            and record["traceSha256"] == digest(folder / "roots.bin")
            and record["snapshotsSha256"] == digest(folder / "roots.bin.ledger")
            and record["ledgerCsvSha256"] == digest(folder / "ledger.csv"), "changed run")
    result = checked_replay(folder, historical(db), MAGIC, signed=False, previous=START)
    check_mainnet(result)
    result.update(host=host, runSha256=digest(output / "run.json"),
                  monitorSha256=digest(output / "monitor.jsonl"))
    return (json.dumps(result, indent=2) + "\n").encode()


def report_mainnet(output, db):
    text = verify_mainnet(output, db, json.loads((output / "run.json").read_bytes()))
    path = output / "summary.json"
    if path.exists():
        require(path.read_bytes() == text, "changed replay report")
    else:
        path.write_bytes(text)
    print("Validated 638,103 historical Conway blocks. V2 digests are hypothetical.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("db", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--prepare", nargs=2, type=Path, metavar=("BUILD", "CONFIG"))
    mode.add_argument("--run", nargs=3, type=Path, metavar=("BUILD", "CONFIG", "PREP"))
    args = parser.parse_args()
    if args.prepare:
        build, config = args.prepare
        build_inputs(build)
        predecessor(args.db)
        prepare(build.resolve() / "v2-analyser", args.db.resolve(), config.resolve(),
                args.output.resolve(), START)
    elif args.run:
        build, config, prep = args.run
        run_mainnet(build.resolve(), args.db.resolve(), config.resolve(), prep.resolve(),
                    args.output.resolve())
    else:
        report_mainnet(args.output, args.db)
