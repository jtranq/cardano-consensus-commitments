"""Roll back divergent v2 elections and dependent Plutus spends on loopback."""

import argparse
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import cbor2

from candidate_faults import ForkWorkload
from candidate_network import MAINNET_OUTPUTS
from cluster import read, write
from divergence import run
from lifecycle import freeze
from long_sync import encode, read_cbor
from linux_trial import digest
from election_trial import decode_block, require
import independent_v2 as other
from election import Distribution, combine, consensus
from pair_input import trie
from check_independent import body


class Elections(ForkWorkload):
    magic = 20261228

    def initialize(self, root):
        genesis = read(root / "shelley-genesis.json")
        self.epoch_length = genesis["epochLength"]
        if genesis["networkMagic"] != self.magic:
            raise ValueError("wrong fork network")
        # These transactions spend and delegate without changing VRF registrations.
        self.keys = {p: bytes.fromhex(entry["vrf"])
                     for p, entry in genesis["extraConfig"]["stakePools"]["data"].items()}
        super().initialize(root)

    def tree(self, snapshot, field):
        if self.keys.keys() != snapshot["pools"].keys():
            raise ValueError("incomplete pool snapshot")
        rows = {bytes.fromhex(p): (entry[field], self.keys[p])
                for p, entry in snapshot["pools"].items()}
        first = Distribution((p, a, k) for p, (a, k) in rows.items())
        second = other.Tree(rows)
        if first.root != second.root or first.total != snapshot["total"][field]:
            raise ValueError("fork distribution mismatch")
        return first.root

    def active(self, snapshot):
        return self.tree(snapshot, "stakeSet")

    def sequence(self, snapshot):
        go, active, mark = (self.tree(snapshot, field)
                            for field in ("stakeGo", "stakeSet", "stakeMark"))
        # At the second boundary the ledger retains all three distributions.
        return go, go, active, mark

    def commitments(self, snapshot):
        roots = self.sequence(snapshot)

        def expected(slot, epoch, ids):
            a, b = roots[epoch:epoch + 2]
            actual = combine(self.magic, slot, epoch, trie(ids), consensus(epoch, a, b))
            check = other.commitment(self.magic, slot, epoch, other.transactions(ids)[0],
                                     other.elections(epoch, a, b))
            if actual != check:
                raise ValueError("fork verifier disagreement")
            return actual

        return expected

    def freeze(self, root, initial, paid, unpaid):
        start = self.active(initial)
        self.archive["initial"] = initial
        self.forks = {}
        freeze(root)
        for name, final in (("short", paid), ("long", unpaid)):
            if self.sequence(final)[0] != start:
                raise ValueError("wrong common stake")
            item = self.archive[name]
            chain = cbor2.loads((root / (name + ".cbor")).read_bytes())
            # A script-invalid transaction can share its ID with a valid one.
            # Check the ledger's invalid-index list as well as the ID schedule.
            if any(cbor2.loads(block)[1][4] for block in chain):
                raise ValueError("invalid script transaction on branch")
            stale = self.commitments(unpaid if name == "short" else paid)
            affected = set()
            for block in chain:
                header, ids = body(block)
                epoch = header[1] // self.epoch_length
                if epoch:
                    if stale(header[1], epoch, ids) == header[10]:
                        raise ValueError("accepted the competing election state")
                    affected.add(epoch)
            if affected != {1, 2}:
                raise ValueError("missing fork boundary")
            item.update(chain=chain, snapshot=final)
            txs = item["payments"]
            scripts = sum(5 in cbor2.loads(tx)[1] for tx in txs)
            if not scripts or not self.archive[name + "Rejection"]:
                raise ValueError("missing script control")
            self.forks[name] = dict(blocks=len(chain), transactions=len(txs),
                                    scripts=scripts, roots=[h.hex() for h in self.sequence(final)])
        if self.forks["short"]["roots"][2] == self.forks["long"]["roots"][2]:
            raise ValueError("stale forecast would be undetectable")
        encode(self.output / "fork.cbor.gz", self.archive)


def files(output):
    return {p: digest(output / p) for p in (
        "fork.cbor.gz", "initial.cbor.gz", "replay/private.json",
        "replay/roots.bin", "replay/resume/roots.bin",
        "replay/roots.bin.ledger", "replay/resume/roots.bin.ledger",
        "replay/ledger.csv", "replay/resume/ledger.csv",
        "replay/prepare/prepare.log", "replay/prepare/native.json",
    )}


def identity(build):
    return dict(candidate=dict(binary=digest(build / "honest"),
                               plan=digest(build / "honest.plan.json")),
                oracle=digest(build / "check-lifecycle"),
                analyser=digest(build / "v2-analyser"),
                analyserPlan=digest(build / "v2-analyser.plan.json"))


def recheck(output, build):
    """Reconstruct both branch commitments and the cold and restarted replay boundary."""
    from v2_replay import BLOCK, ROW, TABLE, checked_replay, check_restored_snapshots, observations
    from pair_input import h

    report = read(output / "summary.json")
    if build is not None:
        require(report["build"] == identity(build), "changed fork build")
    require(report["files"] == files(output), "changed fork files")
    data = read_cbor(output, "fork")
    genesis = read_cbor(output, "initial")
    length = genesis["epochLength"]
    checker = Elections(report["genesisOutputs"], output)
    require(genesis["networkMagic"] == checker.magic and length == report["epochLength"],
            "changed fork genesis")
    checker.keys = {p: bytes.fromhex(v["vrf"])
                    for p, v in genesis["extraConfig"]["stakePools"]["data"].items()}
    start = checker.active(data["initial"])
    for name, tip in (("short", "discarded"), ("long", "recovered")):
        branch, expected = data[name], report["branches"][name]
        snapshot = branch["snapshot"]
        roots = checker.sequence(snapshot)
        require(roots[0] == start and [r.hex() for r in roots] == expected["roots"]
                and roots[2].hex() == report[tip + "StakeRoot"], "wrong branch roots")
        derive = checker.commitments(snapshot)
        last, parent, seen, epochs = -1, None, [], set()
        for i, raw in enumerate(branch["chain"]):
            header, key, ids = decode_block(raw)
            slot = header[1]
            e = slot // length
            require((header[0], header[2]) == (i, parent) and slot > last and e <= 2
                    and header[10] == derive(slot, e, ids) and not cbor2.loads(raw)[1][4],
                    "broken fork or commitment")
            require(e == 0 or not ids, "late payment")
            last, parent = slot, key
            seen.extend(ids)
            epochs.add(e)
        payments = [cbor2.loads(tx) for tx in branch["payments"]]
        require(epochs == {0, 1, 2} and len(branch["chain"]) == expected["blocks"]
                and seen == [h(cbor2.dumps(tx[0])) for tx in payments]
                and len(seen) == expected["transactions"]
                and sum(5 in tx[1] for tx in payments) == expected["scripts"] > 0
                and data[name + "Rejection"] == "PlutusV2 evaluation failed"
                and report[tip] == dict(hash=parent.hex(), block=len(branch["chain"])-1, slot=last),
                "wrong branch transactions or tip")
    short, long = data["short"]["chain"], data["long"]["chain"]
    depth = report["rollbackBlocks"]
    fork = len(short) - depth
    require(0 < depth <= genesis["securityParam"] and 0 < fork < len(short) < len(long)
            and short[:fork] == long[:fork] and short[fork] != long[fork]
            and decode_block(short[fork-1])[0][1] == report["commonSlot"]
            and report["discardedStakeRoot"] != report["recoveredStakeRoot"]
            and report["recoveredStakeRoot"] == start.hex()
            and report["matchedAfterRestart"] is True, "wrong rollback point")
    path = output / "replay"
    receipt = read(path / "private.json")
    entries = []
    for raw in long:
        header, key, ids = decode_block(raw)
        entries.append((header[1] // length, header, key, ids, len(raw)))
        if header[1] >= length:
            break
    result = checked_replay(path, entries, checker.magic, signed=True, previous=None)
    with (path / "resume/ledger.csv").open(newline="") as stream:
        list(observations(stream, entries[-1:], entries[-2][1][1]))
    require(receipt["result"] == result and len(entries) == report["immutableBlocks"]
            and receipt["native"] == read(path / "prepare/native.json")
            and receipt["native"]["slot"] == entries[-2][1][1]
            and receipt["native"]["logSha256"] == digest(path / "prepare/prepare.log")
            and receipt["native"]["analyserSha256"] == report["build"]["analyser"],
            "wrong private replay")
    for arm, directory in (("run", path), ("resumed", path / "resume")):
        r = receipt[arm]
        require(r["traceSha256"] == digest(directory / "roots.bin")
                and r["snapshotsSha256"] == digest(directory / "roots.bin.ledger")
                and r["ledgerCsvSha256"] == digest(directory / "ledger.csv")
                and r["analyserSha256"] == report["build"]["analyser"]
                and r["configSha256"] == receipt["native"]["configSha256"]
                and r["exit"] == 0 and r["networkMagic"] == checker.magic, "wrong analyser")
    row = result["epochs"][-1]
    check_restored_snapshots(path, row)
    size = BLOCK.size + 2 * TABLE.size + ROW.size * (row["pools"] + row["forecastPools"])
    require((path / "resume/roots.bin").read_bytes() == (path / "roots.bin").read_bytes()[-size:],
            "different resumed boundary")
    return report


def exercise(build, cli, output, *, outputs=1000, batches=8, slot_ms=20, heap=512):
    output.mkdir(parents=True)
    before = identity(build)
    workload = Elections(outputs, output, slot_ms, batches=batches, negative=True)
    with TemporaryDirectory() as tmp:
        work = Path(tmp) / "branches"
        report = run(build / "honest", cli, work, workload=workload, elections=workload,
                     heap_mib=heap, slot=slot_ms / 1000, large=outputs == MAINNET_OUTPUTS)
        # The online nodes actually switched branches. Replay each frozen side
        # separately, checking cached, cold and deserialized state at every block.
        root = work / "fork"
        for branch in ("short", "long"):
            subprocess.run([build / "check-lifecycle", "--elections", root / "config.json",
                            root / (branch + ".cbor")], check=True, timeout=180)
        from native_history import compare
        from v2_replay import private

        report["immutableBlocks"] = private(
            build / "v2-analyser", root, output / "replay", workload.archive["long"]["chain"],
            workload.magic, workload.epoch_length,
        )
        # The configuration seeds a private Conway state. Historical elections
        # are injected only into the diagnostic process, never the live nodes.
        compare(build / "check-lifecycle", root / "config.json")
    report.update(branches=workload.forks, genesisOutputs=outputs, invalidScriptsRejected=2,
                  build=before, files=files(output), cli=digest(cli))
    write(output / "summary.json", report)
    recheck(output, build)
    print("Checked v2 rollback", report, flush=True)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print("::notice title=V2 competing branches::" + json.dumps(report, separators=(",", ":")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("build", "cli", "output"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--outputs", type=int, default=1000)
    parser.add_argument("--batches", type=int, default=8)
    parser.add_argument("--slot-ms", type=int, default=20)
    parser.add_argument("--heap-mib", type=int, default=512)
    args = parser.parse_args()
    exercise(args.build.resolve(), args.cli.resolve(), args.output.resolve(),
             outputs=args.outputs, batches=args.batches, slot_ms=args.slot_ms, heap=args.heap_mib)
