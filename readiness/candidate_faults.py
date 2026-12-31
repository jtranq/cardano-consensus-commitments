"""Check commitment rejection and rollback of divergent Plutus workloads."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from candidate_network import MAINNET_OUTPUTS, reject_wrong_answer, seed_outputs
from cluster import MAGIC, PAYMENT, generate, query, read, write
from divergence import run
from integrated import counters
from linux_trial import digest
from long_sync import encode
from measure import blocks
from scenarios import find_event, rejected
from script_workload import scripted
from workload import Submission

BATCHES = 32


class ForkWorkload:
    def __init__(self, count, output, slot_ms=20, *, batches=BATCHES, negative=False):
        self.batches = batches
        self.negative = negative
        self.slot_ms = slot_ms
        self.count = count
        self.output = output

    def initialize(self, root):
        self.genesis = seed_outputs(
            root,
            self.count,
            stream=self.count == MAINNET_OUTPUTS,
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
        magic = g["networkMagic"]
        model = query(cli, short, magic, "protocol-parameters")["costModels"][
            "PlutusV2"
        ]
        self.archive = dict(genesis=self.genesis, model=model)
        schedules = []
        for role, log, target in (("short", short, recipient), ("long", long, wallet)):
            # The same initial UTxO is spent twice on disconnected chains.
            # Only the losing chain sends the funds to a delegated address.
            batches, bad = scripted(seed, (wallet, target, funds[wallet]), model, self.batches)
            txs = [tx for batch in batches for tx in batch]
            # A full mempool can block submission until the 2% pool wins
            # another slot. Allow one forecast window on the slower clock.
            timeout = max(15, 720 * self.slot_ms / 1000)
            with closing(
                Submission(log.parent / "node.socket", magic, timeout=timeout)
            ) as conn:
                for index, tx in enumerate(txs):
                    if index == 1 and self.negative:
                        self.archive[role + "Rejection"] = reject_wrong_answer(conn, bad)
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


def archive_rejection(work, output, mode):
    network = work / mode
    _, _, header, _ = min(blocks(network / "producer/db"), key=lambda row: row[1][0])
    event = find_event(network / "validator/events.jsonl", "InvalidBlock")
    encode(output / f"{mode}-rejection.cbor.gz", dict(header=header, event=event))


def exercise(binary, cli, stock, incompatible, output, work, count, heap, slot_ms=20):
    output.mkdir(parents=True)
    seed = work / "seed"
    generate(cli, seed)
    results = dict(
        genesisOutputs=count,
        heapMiB=heap,
        forkSlotMs=slot_ms,
        node=digest(binary),
        cli=digest(cli),
        stock=digest(stock),
        incompatible=digest(incompatible),
    )

    def negatives():
        workload = ForkWorkload(count, output)
        for mode, peer in (("missing", stock), ("wrong", incompatible)):
            results[mode] = rejected(
                binary,
                cli,
                peer,
                seed,
                work / mode,
                mode == "missing",
                # Both cold starts must fit inside epoch zero.
                k=700 if count == MAINNET_OUTPUTS else 5,
                prepare=workload.initialize,
                heap_mib=heap,
            )
            archive_rejection(work, output, mode)
            results[mode]["genesis"] = workload.genesis
            write(output / "faults.json", results)
            print(mode, results[mode]["error"], flush=True)

    def branches():
        return run(
            binary,
            cli,
            work / "branches",
            workload=ForkWorkload(count, output, slot_ms),
            heap_mib=heap,
            slot=slot_ms / 1000,
            large=count == MAINNET_OUTPUTS,
        )

    if count == MAINNET_OUTPUTS:
        # The fork spends two full epochs waiting for stake rotation. The
        # negative fixtures have separate keys, databases and listening ports.
        results["before"] = counters()
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(branches)
            negatives()
            results["fork"] = future.result()
        results["after"] = counters()
    else:
        negatives()
        results["fork"] = branches()
    write(output / "faults.json", results)
    print("Rolled back", results["fork"]["rollbackBlocks"], "blocks and restarted")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("binary", "cli", "stock", "incompatible", "output"):
        cli.add_argument(name, type=Path)
    cli.add_argument("--outputs", type=int, required=True)
    cli.add_argument("--heap-mib", type=int, required=True)
    cli.add_argument("--work", type=Path)
    cli.add_argument("--fork-slot-ms", type=int)
    args = cli.parse_args()
    if args.fork_slot_ms is None:
        args.fork_slot_ms = 600 if args.outputs == MAINNET_OUTPUTS else 20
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
            args.fork_slot_ms,
        )
