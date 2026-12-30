"""Check commitment rejection and rollback of divergent Plutus workloads."""

import argparse
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from candidate_network import seed_outputs
from cluster import MAGIC, PAYMENT, generate, query, read, write
from divergence import run
from linux_trial import digest
from long_sync import encode
from measure import blocks
from scenarios import rejected
from script_workload import scripted
from workload import Submission

BATCHES = 32


class ForkWorkload:
    def __init__(self, count, output):
        self.count = count
        self.output = output

    def initialize(self, root):
        self.genesis = seed_outputs(
            root,
            self.count,
            archive=(
                self.output / f"{root.name}.cbor.gz"
                if root.name != "fork"
                else self.output / "initial.cbor.gz"
            ),
        )

    def submit(self, cli, seed, short, long):
        g = read(seed / "shelley-genesis.json")
        funds = g["extraConfig"]["initialFunds"]["data"]
        (wallet,) = (k for k in funds if len(k) == 58)
        recipient = next(k for k in funds if len(k) == 114)
        model = query(cli, short, MAGIC, "protocol-parameters")["costModels"][
            "PlutusV2"
        ]
        self.archive = dict(genesis=self.genesis, model=model)
        schedules = []
        for role, log, target in (("short", short, recipient), ("long", long, wallet)):
            # The same initial UTxO is spent twice on disconnected chains.
            # Only the losing chain sends the funds to a delegated address.
            batches, _ = scripted(seed, (wallet, target, funds[wallet]), model, BATCHES)
            txs = [tx for batch in batches for tx in batch]
            with closing(Submission(log.parent / "node.socket", MAGIC)) as conn:
                for tx in txs:
                    conn.submit(tx.tx)
            self.archive[role] = dict(payments=[tx.tx for tx in txs])
            schedules.append([(0, tx.txid.hex()) for tx in txs])
        return *schedules, sum(bool(b) for b in batches) * PAYMENT

    def freeze(self, root, initial, paid, unpaid):
        def weights(snapshot):
            return {
                bytes.fromhex(k): v["stakeSet"] for k, v in snapshot["pools"].items()
            }

        self.archive["initial"] = weights(initial)
        for role, final in (("short", paid), ("long", unpaid)):
            branch = sorted(blocks(root / role / "db"), key=lambda b: b[1][0])
            self.archive[role].update(
                headers=[row[2] for row in branch],
                counts=[len(row[3]) for row in branch],
                final=weights(final),
            )
        encode(self.output / "fork.cbor.gz", self.archive)


def exercise(binary, cli, stock, incompatible, output, work, count, heap):
    output.mkdir(parents=True)
    seed = work / "seed"
    generate(cli, seed)
    results = dict(
        genesisOutputs=count,
        heapMiB=heap,
        node=digest(binary),
        cli=digest(cli),
        stock=digest(stock),
        incompatible=digest(incompatible),
    )
    workload = ForkWorkload(count, output)
    for mode, peer in (("missing", stock), ("wrong", incompatible)):
        results[mode] = rejected(
            binary,
            cli,
            peer,
            seed,
            work / mode,
            mode == "missing",
            prepare=workload.initialize,
            heap_mib=heap,
        )
        results[mode]["genesis"] = workload.genesis
        print(mode, results[mode]["error"], flush=True)
    results["fork"] = run(
        binary, cli, work / "branches", workload=workload, heap_mib=heap
    )
    write(output / "faults.json", results)
    print("Rolled back", results["fork"]["rollbackBlocks"], "blocks and restarted")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("binary", "cli", "stock", "incompatible", "output"):
        cli.add_argument(name, type=Path)
    cli.add_argument("--outputs", type=int, required=True)
    cli.add_argument("--heap-mib", type=int, required=True)
    cli.add_argument("--work", type=Path)
    args = cli.parse_args()
    if args.work:
        args.work.mkdir(mode=0o700)
    with TemporaryDirectory() as tmp:
        exercise(
            args.binary.resolve(),
            args.cli.resolve(),
            args.stock.resolve(),
            args.incompatible.resolve(),
            args.output.resolve(),
            (args.work or Path(tmp)).resolve(),
            args.outputs,
            args.heap_mib,
        )
