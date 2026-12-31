"""Check forecast promotion and real VRF key changes at archived Conway tips."""

import argparse
import csv
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import tarfile
import subprocess

import cbor2
import zstandard

from check_independent import pools, rejected, require
import independent_v2 as second
from pair_input import MAGIC, trie
import stake
from verify_v2 import Anchor, verify_pool

ROOT = Path(__file__).resolve().parents[1]
RESULT = ROOT / "results/qualification/handoffs.json"
BASE = "https://pub-b844360df4774bb092a2bb2043b888e5.r2.dev/mainnet/"


class Cursor(bytes):
    """Read-only input for the reference snapshot walker."""

    position = 0

    def tell(self):
        return self.position

    def seek(self, i):
        self.position = i

    def read(self, n):
        i = self.position
        self.position += n
        return self[i:i+n]


def state(point):
    command = ["curl", "-fsSL", "--max-time", "300", BASE + point + ".tar.zst"]
    with subprocess.Popen(command, stdout=subprocess.PIPE) as job:
        try:
            with (zstandard.ZstdDecompressor().stream_reader(job.stdout, closefd=False) as stream,
                  tarfile.open(fileobj=stream, mode="r|", bufsize=1 << 20) as archive):
                for entry in archive:
                    if entry.name == point + "/state" and entry.isfile():
                        require(0 < entry.size <= 1 << 30, "unexpected state size")
                        return Cursor(archive.extractfile(entry).read())
        finally:
            # The state is followed by separate ledger tables we do not use.
            job.terminate()
    raise ValueError("missing ledger snapshot")


def derive(data, epoch):
    # Only for the snapshot version and immutable inputs in the manifest.
    stake.expect(data, b"\x82\x01\x82\x87")
    for _ in range(6):
        stake.skip(data)
    stake.expect(data, b"\x82")
    stake.skip(data)
    stake.expect(data, b"\x82\x02\x84")
    stake.skip(data)
    stake.expect(data, b"\x87" + cbor2.dumps(epoch))
    stake.skip(data)
    stake.skip(data)
    stake.expect(data, b"\x84")
    stake.skip(data)
    stake.skip(data)
    stake.expect(data, b"\x84")
    start = data.tell()
    mark = stake.distribution(data, 10, with_vrf=True)
    active = stake.distribution(data, 10, with_vrf=True)
    forecast, next_stats, mid = second.snapshot(data, start)
    current, stats, end = second.snapshot(data, mid)
    require(data.tell() == end and mark == forecast and active == current,
            "credential accumulation and reference disagree")
    for _ in range(4):
        stake.skip(data)
    observed, total = cbor2.load(data)
    require(observed.keys() == active.keys() and total == stats["total"], "wrong nesPd")
    for p, (amount, vrf) in current.items():
        require(observed[p] == [Fraction(amount, total), amount, vrf], "nesPd row")
    return (current, forecast), (stats, next_stats)


def audit(data, epoch, point):
    tables, sizes = derive(data, epoch)
    current, future = tables
    active, forecast = map(second.Tree, tables)
    slot = int(point.split(".")[0])
    # This test isolates pool openings. No mainnet header signed this digest.
    tx = trie([])
    pair = second.elections(epoch, active.root, forecast.root)
    root = second.commitment(MAGIC, slot, epoch, tx, pair)
    context = MAGIC, slot, epoch, root
    original = Anchor(MAGIC, slot, epoch, root.hex())
    proofs = pools(tables, context, tx)
    changes = []
    for pool in sorted(current.keys() & future.keys()):
        money, new = future[pool]
        old = current[pool][1]
        if new == old:
            continue
        proof = forecast.prove(pool, 1)
        opening = dict(txRoot=tx.hex(), otherRoot=active.root.hex(), opening=proof.hex())
        require(rejected(verify_pool, original, epoch + 1, pool.hex(), old.hex(),
                         money, forecast.total, opening)
                and rejected(second.verify, context, epoch + 1, pool, old, money, forecast.total,
                             tx, active.root, proof), "accepted previous VRF key")
        changes.append(dict(pool=pool.hex(), before=old.hex(), after=new.hex(),
                            forecastAmount=money, opening=proof.hex()))
    return dict(epoch=epoch, point=point, stateSha256=sha256(data).hexdigest(),
                current=sizes[0], forecast=sizes[1], proofs=proofs, rotations=changes,
                syntheticRoot=root.hex())


def check(rows, historical):
    require([r["epoch"] for r in rows] == [647, 648, 649, *range(664, 671)], "missing handoff")
    promoted = 0
    for row in rows:
        e = row["epoch"]
        if e in historical:
            meta = historical[e]
            require(row["point"] == meta["lastSlot"] + "." + meta["tip"]
                    and row["current"]["total"] == int(meta["activeStake"])
                    and row["current"]["eligibleEntries"] == int(meta["pools"]),
                    "historical tip or pool totals changed")
        if e + 1 in historical:
            require(row["forecast"]["total"] == int(historical[e + 1]["activeStake"]),
                    "next epoch total differs")
        for rotation in row["rotations"]:
            proof = bytes.fromhex(rotation["opening"])
            anchor = Anchor(MAGIC, int(row["point"].split(".")[0]), e, row["syntheticRoot"])
            opening = dict(txRoot=trie([]).hex(), otherRoot=row["proofs"]["roots"][0],
                           opening=proof.hex())
            values = rotation["forecastAmount"], row["forecast"]["total"], opening
            ctx = MAGIC, anchor.slot, e, bytes.fromhex(row["syntheticRoot"])
            claim = ctx, e + 1, bytes.fromhex(rotation["pool"])
            opening_args = (*values[:2], trie([]), bytes.fromhex(opening["otherRoot"]), proof)
            weight = verify_pool(anchor, e + 1, rotation["pool"], rotation["after"], *values)
            require(weight == second.verify(*claim, bytes.fromhex(rotation["after"]), *opening_args),
                    "key rotation weight")
            require(rejected(verify_pool, anchor, e + 1, rotation["pool"],
                             rotation["before"], *values)
                    and rejected(second.verify, *claim, bytes.fromhex(rotation["before"]),
                                 *opening_args), "stale VRF accepted")
    for a, b in zip(rows, rows[1:]):
        if a["epoch"] + 1 == b["epoch"]:
            require(a["proofs"]["roots"][1] == b["proofs"]["roots"][0]
                    and a["forecast"] == b["current"], "forecast did not promote")
            promoted += 1
    return dict(promotions=promoted, rotations=sum(len(r["rotations"]) for r in rows),
                openings=sum(r["proofs"]["valid"] for r in rows),
                rejected=sum(r["proofs"]["rejected"] for r in rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="download and check each raw state")
    args = parser.parse_args()
    rows = json.loads(RESULT.read_text())
    with (ROOT / "results/readiness/0-on.csv").open() as f:
        print(check(rows, {int(r["epoch"]): r for r in csv.DictReader(f)}))
    if args.fetch:
        for row in rows:
            data = state(row["point"])
            require(sha256(data).hexdigest() == row["stateSha256"], "changed state bytes")
            require(audit(data, row["epoch"], row["point"]) == row, "changed proof trial")
            print("Reproduced epoch", row["epoch"], flush=True)
            del data
    else:
        print("Checked archived handoffs. Use --fetch for credential-level reconstruction.")
