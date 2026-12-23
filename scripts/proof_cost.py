#!/usr/bin/env python3
"""Time checking each claim against an external root in the Python verifier."""

import argparse
import json
from pathlib import Path
import time

from report import stats
from verify import combine, output, row, u64, verify


def benchmark(example, trusted, n):
    verify(example, trusted)
    fields = {k: bytes.fromhex(v) if isinstance(v, str) else v for k, v in example.items()}
    context = fields["network"], fields["slot"], fields["epoch"]
    roots = [fields[name] for name in ("transactions", "utxo", "stake")]
    pool = fields["poolId"] + u64(fields["lovelace"])
    checks = [
        ("tx", lambda: row(1, fields["txIndex"], 0, fields["txId"], fields["txProof"])),
        ("output", lambda: output(fields["key"], fields["output"], fields["outputProof"])),
        ("stake", lambda: row(4, fields["stakeIndex"], fields["total"], pool, fields["stakeProof"])),
    ]
    results = {}
    for i, (name, check) in enumerate(checks):
        samples = []
        for _ in range(n):
            start = time.perf_counter_ns()
            roots[i] = check()
            if combine(*context, *roots) != trusted:
                raise ValueError("bad root")
            samples.append(time.perf_counter_ns() - start)
        results[name] = {"verifyNs": stats(samples), "repetitions": n,
                         "pathAndSiblingRootsBytes": 64 + len(fields[name+"Proof"])}
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("example", type=Path)
    parser.add_argument("--root", required=True, type=bytes.fromhex)
    parser.add_argument("--repetitions", type=int, default=10000)
    args = parser.parse_args()
    print(json.dumps(benchmark(json.loads(args.example.read_text()), args.root, args.repetitions),
                     indent=2))
