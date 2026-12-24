"""Sample block demand and active stake from the pinned mainnet window."""

import argparse
from array import array
import csv
import json
from pathlib import Path
import random

from archive import FIRST, END, INDEX, CHUNK, RECORD, audit
from readiness_report import inputs


def demands(work, count):
    # Stratify by count. Within a count the selection spans the whole
    # chronological window. Restore a fixed randomized order for the run.
    by_count = {}
    for meta in audit(work, FIRST, END):
        folder = work / "trace" / str(meta["epoch"])
        with (folder / "blocks.bin").open("rb") as trace:
            for _ in range(meta["blocks"]):
                slot, epoch, n = RECORD.unpack(trace.read(RECORD.size))
                if epoch != meta["epoch"]:
                    raise ValueError("unexpected epoch")
                by_count.setdefault(n, array("Q")).append(slot)
                trace.seek(n * 32, 1)
    total = sum(map(len, by_count.values()))
    if count < 1 or count > total:
        raise ValueError("invalid sample size")
    selected = []
    start = 0
    i = 0
    for n, slots in sorted(by_count.items()):
        while i < count:
            index = ((2 * i + 1) * total) // (2 * count)
            if index >= start + len(slots):
                break
            selected.append((slots[index - start], n))
            i += 1
        start += len(slots)
    result = []
    immutable = work / "full/db/immutable"
    last = None
    for slot, n in sorted(selected):
        chunk = slot // CHUNK
        if chunk != last:
            base = immutable / f"{chunk:05}"
            data = base.with_suffix(".secondary").read_bytes()
            index = list(INDEX.iter_unpack(data))
            end = base.with_suffix(".chunk").stat().st_size
            sizes = {
                r[-1]: (index[j + 1][0] if j + 1 < len(index) else end) - sum(r[:3])
                for j, r in enumerate(index)
            }
            last = chunk
        result.append(dict(mainnetSlot=slot, transactions=n, bodyBytes=sizes[slot]))
    random.Random(640669).shuffle(result)
    return result


def write(work, samples, output, count):
    meta = json.loads((work / "trace" / str(FIRST) / "audit.json").read_text())
    pools = inputs(samples, FIRST, meta["activeStake"])
    output.mkdir(parents=True, exist_ok=True)
    (output / "weights.json").write_text(json.dumps(sorted(pools.values(), reverse=True)) + "\n")
    traffic = demands(work, count)
    with (output / "traffic.csv").open("w") as f:
        writer = csv.DictWriter(f, fieldnames=traffic[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(traffic)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("work", "samples", "output"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--blocks", type=int, default=1024)
    args = parser.parse_args()
    write(args.work, args.samples, args.output, args.blocks)
