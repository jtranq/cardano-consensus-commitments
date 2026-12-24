"""Cross two short Conway epochs before the rolling stake digest can finish."""

import argparse
from contextlib import closing
from pathlib import Path
import tempfile

from testnet import (
    MAGIC,
    PAYMENT,
    Submission,
    distribution,
    generate,
    header_fields,
    network,
    next_adoption,
    node,
    populate,
    ports,
    query,
    read,
    transfers,
    wait_for,
    write,
)
from wan import canonical
from phases import summarize

K = 120
LENGTH = 20 * K


def check(traces, first):
    for op in ("forge", "validate"):
        actual = sorted(slot for slot, phase, *_ in traces if phase == op + ".miss")
        if actual != first:
            raise ValueError(f"expected a cold {op} at each first block")
    if any(phase == "prepare.complete" for _, phase, *_ in traces):
        raise ValueError("stake preparation unexpectedly finished")


def run(binary, cli, fixture, work):
    seed, root = work / "seed", work / "trial"
    generate(cli, seed)
    weights = read(fixture / "weights.json")
    details = populate(seed, weights)
    payment = next(
        batch[0] for batch in transfers(cli, seed, details, fixture / "traffic.csv", 48) if batch
    )
    network(seed, seed, root, MAGIC, k=K, slot=0.01)
    snapshots = {}
    with node(
        binary, seed, root, "producer", ports(1)[0], [], 1, ipc=True, eventlog=True, heap_mib=512
    ) as log:
        with log.open() as stream:
            while len(snapshots) < 3:
                adopted = wait_for(lambda: next_adoption(stream), 35, "no adoption")
                epoch = adopted["slot"] // LENGTH
                if epoch in snapshots:
                    continue
                if epoch != len(snapshots):
                    raise ValueError("skipped an epoch")
                snapshots[epoch] = query(cli, log, MAGIC, "stake-snapshot", "--all-stake-pools")
                if epoch == 0:
                    with closing(Submission(log.parent / "node.socket", MAGIC)) as conn:
                        conn.submit(payment.tx)
        tip = query(cli, log, MAGIC, "tip")
    roots = [distribution(s) for s in snapshots.values()]
    total = [s["total"]["stakeSet"] for s in snapshots.values()]
    if roots[0] != roots[1] or roots[1] == roots[2] or total[2] - total[0] != PAYMENT:
        raise ValueError("stake rotation or payment missing")
    first, slots, txs = {}, [], []
    for _, body, _, ids in canonical(log.parent / "db", tip):
        slot = body[1]
        epoch = slot // LENGTH
        first.setdefault(epoch, slot)
        slots.append(dict(slot=slot, mode="on"))
        txs.extend(ids)
        if body[10:] != header_fields(MAGIC, slot, epoch, ids, roots[epoch]):
            raise ValueError("invalid header after incomplete preparation")
    if txs != [payment.txid]:
        raise ValueError("unexpected payment sequence")
    phases, metrics = summarize(log.parent / "node.eventlog", slots, "producer")
    check(phases["spans"], list(first.values()))
    return dict(
        epochSlots=LENGTH,
        blocks=len(slots),
        firstSlots=list(first.values()),
        active=total,
        roots=[r.hex() for r in roots],
        **metrics,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("binary", "cli", "fixture", "output"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        write(args.output, run(args.binary.resolve(), args.cli.resolve(), args.fixture, Path(tmp)))
