"""Time only the pinned commitment library and check each returned digest."""

from hashlib import sha256
from io import BytesIO
import platform
from struct import pack, unpack
import subprocess
from statistics import median

import cbor2

from sites_report import MAGIC, payment_block, percentile, read, read_cbor
from long_sync import vm

PASSES = 12


def workload(folder):
    chain = read_cbor(folder, "chain")
    stake = read(folder / "run.json")["chain"]["stakeRoots"]
    txs = iter(t for batch in chain["payments"] for t in batch)
    blocks = {epoch: [] for epoch in sorted(chain["active"])}
    for sample, header in zip(chain["samples"], chain["headers"], strict=True):
        body, _ = cbor2.loads(header)
        ids, expected = payment_block([next(txs) for _ in range(sample["txs"])])
        if tuple(body[6:8]) != expected:
            raise ValueError("transaction sequence does not reconstruct the block")
        blocks[sample["epoch"]].append((body[1], ids, body[10]))
    if next(txs, None) is not None:
        raise ValueError("unused transactions")

    data = bytearray(pack(">QI", MAGIC, len(blocks)))
    checks = []
    for epoch, rows in blocks.items():
        pools = chain["active"][epoch]
        data.extend(pack(">QQI", epoch, sum(pools.values()), len(pools)))
        for key, weight in sorted(pools.items()):
            data.extend(key + pack(">Q", weight))
        checks.append(
            ("pool", (len(pools) + 15) // 16, bytes.fromhex(stake[str(epoch)]))
        )
        data.extend(pack(">I", len(rows)))
        for slot, ids, digest in rows:
            data.extend(pack(">QI", slot, len(ids)) + b"".join(ids))
            checks.append(("block", 1, digest))
    return bytes(data), checks


def measure(binary, data):
    before = vm()
    outputs = [
        subprocess.check_output([binary.resolve()], input=data) for _ in range(PASSES)
    ]
    return dict(
        inputSha256=sha256(data).hexdigest(),
        binarySha256=sha256(binary.read_bytes()).hexdigest(),
        system=platform.system(),
        machine=platform.machine(),
        swapDelta=[end - start for start, end in zip(before, vm())],
        outputs=outputs,
    )


def timings(raw, checks):
    stream = BytesIO(raw)
    batches, blocks = [], []
    for kind, count, expected in checks:
        encoded = stream.read(count * 8)
        if len(encoded) != count * 8 or stream.read(32) != expected:
            raise ValueError("missing timing or incorrect commitment")
        (batches if kind == "pool" else blocks).extend(unpack(f">{count}Q", encoded))
    if stream.read(1):
        raise ValueError("trailing timing data")
    return batches, blocks


def summarize(record, data, checks):
    if (
        record["inputSha256"] != sha256(data).hexdigest()
        or len(record["outputs"]) != PASSES
    ):
        raise ValueError("different timing input or pass count")

    def stats(values):
        tail = [percentile(row, 0.99) for row in values]
        return dict(
            callsPerPass=len(values[0]),
            p99Ns=tail,
            medianP99Ns=median(tail),
            maximumNs=max(map(max, values)),
        )

    pools, transactions = zip(*(timings(raw, checks) for raw in record["outputs"]))
    return dict(
        **{k: v for k, v in record.items() if k != "outputs"},
        passes=PASSES,
        poolBatches=stats(pools),
        transactionAndParent=stats(transactions),
    )
