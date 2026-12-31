"""Exercise a real chain switch where two branches have different active stake."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
import shutil
import tempfile

import cbor2

from workload import digest
from cluster import (
    MAGIC,
    PAYMENT,
    configure,
    generate,
    node,
    ports,
    prepare_payments,
    query,
    read,
    submit,
    wait_for,
    write,
)
from measure import blocks, combine, distribution, trie
from scenarios import find_event

K = 120
EPOCH = K * 20


def split_stake(seed, winner=225):
    # The losing branch must stay within k blocks. The winner also has
    # to overtake it within the header forecast horizon at the fork point.
    # Otherwise ChainSync correctly disconnects with CandidateTooSparse.
    path = seed / "shelley-genesis.json"
    genesis = read(path)
    extra = genesis["extraConfig"]
    weights = {}
    for i, share in enumerate((20, winner, 980 - winner), start=1):
        key = read(seed / f"pools-keys/pool{i}/cold.vkey")
        weights[digest(cbor2.loads(bytes.fromhex(key["cborHex"])), 28).hex()] = share
    delegated = extra["stakeCredentials"]["data"]
    funds = extra["initialFunds"]["data"]
    if set(delegated.values()) != set(weights):
        raise ValueError("not all three pools have delegated stake")
    for pool, share in weights.items():
        addresses = sorted(a for a in funds if len(a) == 114 and delegated[a[-56:]] == pool)
        if not addresses:
            raise ValueError("missing pool funds")
        q, rem = divmod(share * 800_000_000_000, len(addresses))
        for i, a in enumerate(addresses):
            funds[a] = q + int(i < rem)
    genesis["protocolParams"]["rho"] = 0
    write(path, genesis)


def snapshot(cli, log, magic=MAGIC):
    return query(cli, log, magic, "stake-snapshot", "--all-stake-pools")


def check_chain(folder, common, txs, first_root, final_root, tip, *, expected_root=None):
    chain = sorted(blocks(folder), key=lambda entry: entry[1][0])
    observed = []
    parent = None
    after = None
    for height, (key, body, _, ids) in enumerate(chain):
        slot = body[1]
        epoch = slot // EPOCH
        if body[0] != height or body[2] != parent or epoch > 2:
            raise ValueError("invalid branch")
        observed.extend((epoch, tx.hex()) for tx in ids)
        stake = first_root if epoch < 2 else final_root
        expected = (combine(MAGIC, slot, epoch, trie(ids), stake) if expected_root is None
                    else expected_root(slot, epoch, ids))
        if body[10:] != [expected]:
            raise ValueError(f"unexpected stake or transaction root at {slot}")
        if parent == bytes.fromhex(common):
            after = key
        parent = bytes.fromhex(key)
    if not after or observed != txs or tip["hash"] != parent.hex() or epoch != 2:
        raise ValueError("branch contents or boundary differ")
    return after


def run(binary, cli, work, *, workload=None, heap_mib=128, slot=0.02, large=False,
        on_frozen=None, elections=None):
    work.mkdir(mode=0o700)
    root = work / "fork"
    seed = work / "seed"
    magic = MAGIC if elections is None else elections.magic
    generate(cli, seed, pools=3, magic=magic)
    split_stake(seed, winner=450 if large else 225)
    if workload is None:
        ((payment, txid),) = prepare_payments(cli, seed, 1)
    configure(seed, root, magic, k=K, slot=slot)
    if workload is not None:
        workload.initialize(root)
    a, b = ports(2)

    def launch(*args):
        return node(
            binary, seed, root, *args, heap_mib=heap_mib,
            startup_timeout=1800 if workload else 30,
            shutdown_timeout=300 if workload else 20,
        )

    def has_tip(cli, log, minimum):
        tip = query(cli, log, magic, "tip")
        height = tip.get("block")
        return tip if isinstance(height, int) and height >= minimum else None

    def reached(log, slot, height):
        tip = has_tip(cli, log, height)
        return tip if tip and tip["slot"] >= slot else None

    interval = max(0.05, slot)
    with launch("short", a, [], 1) as log:
        wait_for(lambda: has_tip(cli, log, 1), max(40, slot * 650), "common prefix", interval=interval)
        initial = snapshot(cli, log, magic)
    common, prefix, *_ = max(blocks(root / "short/db"), key=lambda entry: entry[1][0])
    shutil.copytree(root / "short/db", root / "long/db")
    with ExitStack() as winner:
        with ExitStack() as loser:
            # Two sequential cold starts can consume the 720-slot forecast
            # window before the short branch even gets to elect a leader.
            if large:
                with ThreadPoolExecutor(max_workers=1) as executor:
                    future = executor.submit(winner.enter_context, launch("long", b, [], 2))
                    short = loser.enter_context(launch("short", a, [], 1))
                    long = future.result()
            else:
                long = winner.enter_context(launch("long", b, [], 2))
                short = loser.enter_context(launch("short", a, [], 1))
            if workload is None:
                submit(cli, short, magic, payment)
                short_txs, long_txs, expected = [(0, txid)], [], PAYMENT
            else:
                short_txs, long_txs, expected = workload.submit(cli, seed, short, long)
                txid = short_txs[0][1]
            losing = wait_for(
                lambda: reached(short, 2 * EPOCH, 1),
                max(125, slot * 6000),
                "stake rotation",
                interval=interval,
            )
            paid = snapshot(cli, short, magic)
        winning = wait_for(
            lambda: reached(long, 2 * EPOCH, losing["block"] + 4),
            max(32, slot * 600),
            "longer competing branch",
        )
        unpaid = snapshot(cli, long, magic)

    # Shutdown may have allowed another block before the chain was frozen.
    def frozen(name, tip):
        db = root / name / "db"
        key, body, *_ = max(blocks(db), key=lambda entry: entry[1][0])
        if body[1] // EPOCH != tip["epoch"] or body[0] < tip["block"]:
            raise ValueError("unexpected last block")
        return dict(hash=key, block=body[0], slot=body[1])

    losing = frozen("short", losing)
    winning = frozen("long", winning)
    active = distribution if elections is None else elections.active
    initial_root, paid_root, unpaid_root = map(active, (initial, paid, unpaid))
    change = paid["total"]["stakeSet"] - unpaid["total"]["stakeSet"]
    if change != expected or initial_root != unpaid_root or paid_root == unpaid_root:
        raise ValueError("the branches did not develop the expected stake difference")
    short_child = check_chain(
        root / "short/db", common, short_txs, initial_root, paid_root, losing,
        expected_root=elections.commitments(paid) if elections else None,
    )
    long_child = check_chain(
        root / "long/db", common, long_txs, initial_root, unpaid_root, winning,
        expected_root=elections.commitments(unpaid) if elections else None,
    )
    if workload is not None:
        workload.freeze(root, initial, paid, unpaid)
    depth = losing["block"] - prefix[0]
    if short_child == long_child or not 1 <= depth <= K or winning["block"] <= losing["block"]:
        raise ValueError("no rollbackable fork")

    # After adoption the node can discard the losing branch's volatile blocks.
    if on_frozen is not None:
        on_frozen(root)

    def recovered(log):
        tip = wait_for(lambda: has_tip(cli, log, winning["block"]), 180 if workload else 40, "winning tip")
        observed = snapshot(cli, log, magic)
        if (
            tip["hash"] != winning["hash"]
            or active(observed) != unpaid_root
            or (elections is not None and observed != unpaid)
            or find_event(log, "InvalidBlock")
        ):
            raise ValueError("tip or active stake did not recover")

    with launch("long", b, []) as long:
        with launch("short", a, [b]) as short:
            wait_for(
                lambda: find_event(short, "TraceAddBlockEvent.SwitchedToAFork"),
                180 if workload else 40,
                "fork switch",
            )
            recovered(short)
    with launch("short", a, []) as short:
        recovered(short)
    return dict(
        commonSlot=prefix[1],
        epochLength=EPOCH,
        rollbackBlocks=depth,
        removedPayment=txid,
        activeStakeDifference=change,
        discardedStakeRoot=paid_root.hex(),
        recoveredStakeRoot=unpaid_root.hex(),
        discarded=losing,
        recovered=winning,
        matchedAfterRestart=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("binary", "cli", "output"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--work", type=Path)
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("expected a positive number of rounds")
    results = []
    with tempfile.TemporaryDirectory() as temp:
        work = (args.work or Path(temp) / "divergence").resolve()
        work.mkdir(mode=0o700)
        for i in range(args.rounds):
            result = run(args.binary.resolve(), args.cli.resolve(), work / str(i))
            print(i, result, flush=True)
            results.append(result)
        args.output.mkdir(exist_ok=True, parents=True)
        write(args.output / "divergence.json", results)
