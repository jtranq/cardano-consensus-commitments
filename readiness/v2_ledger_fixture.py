"""Test the replay snapshot reader on the pinned mainnet state and its next block."""

import argparse
from fractions import Fraction
from hashlib import file_digest, sha256
import json
import mmap
from pathlib import Path

import cbor2

from archive import blocks, unpack
from check_independent import pools, require, tx_cases
from election import Distribution, combine, consensus
from independent_ledger import snapshot
import independent_v2 as second
from pair_input import MAGIC, trie
import stake

ROOT = Path(__file__).resolve().parents[1]
RESULT = ROOT / "results/qualification/ledger-674.json"
STATE = "e153b0ff526a1f4bc51b442cb1452dac3db0819563f8de1f1f0a633629ae39f8"
PARENT = "bca43e36f86f266ac51f0666c3973c253ce5699c99f2c3aeb1db7d4840504e8a"


def audit(state, chunk):
    with chunk.open("rb") as f:
        expected, = (line.split()[0] for line in (ROOT / "fixtures.sha256").read_text().splitlines()
                     if line.endswith("  downloads/09536.tar.zst"))
        require(file_digest(f, "sha256").hexdigest() == expected, "wrong immutable archive")
    files = unpack(chunk, 9536)
    header, key, ids, _ = next(blocks(files["chunk"], files["secondary"], 9536))
    require(header[:3] == [14342238, 205977601, bytes.fromhex(PARENT)], "wrong successor")
    slot = header[1]
    tables, summaries = [], []
    with state.open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
        # These offsets apply only to this exact file. CI replay uses framed snapshots.
        require(sha256(data).hexdigest() == STATE, "wrong mainnet state")
        for left, right in ((338620245, 427467379), (249817000, 338620240)):
            table, summary = snapshot(data[left:right])
            data.seek(left)
            reference = stake.distribution(data, fields=11, with_vrf=True)
            require(data.tell() == right and reference == table, "pool summary disagreement")
            tables.append(table)
            summaries.append(summary)
        data.seek(517882760)
        active, denominator = cbor2.load(data)
        require(data.tell() == 518138295 and denominator == summaries[0]["stake"]
                and active.keys() == tables[0].keys(), "nesPd metadata")
        for pool, (n, vrf) in tables[0].items():
            require(active[pool] == [Fraction(n, denominator), n, vrf], "nesPd entry")

    roots = [Distribution((p, n, k) for p, (n, k) in t.items()).root for t in tables]
    state_root = consensus(674, *roots)
    tx = trie(ids)
    value = combine(MAGIC, slot, 674, tx, state_root)
    context = MAGIC, slot, 674, value
    proofs = pools(tables, context, tx)
    paths = tx_cases(ids, context=context, state=state_root)
    common = tables[0].keys() & tables[1].keys()
    changes = sum(tables[0][p][1] != tables[1][p][1] for p in common)
    # Removing even a zero-balance pool must change each digest.
    for i, table in enumerate(tables):
        filtered = {p: v for p, v in table.items() if v[0]}
        require(len(filtered) < len(table) and second.Tree(filtered).root != roots[i],
                "insensitive to zero balances")
    return dict(epoch=674, checkpoint=205977556, stateSha256=STATE, parent=PARENT,
                successor=slot, header=key.hex(), archiveSha256=expected, signed=False,
                current=summaries[0], forecast=summaries[1], changedVrf=changes,
                added=len(tables[1])-len(common), removed=len(tables[0])-len(common),
                commitment=value.hex(), proofs=proofs, paths=paths)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("state", type=Path)
    parser.add_argument("chunk", type=Path)
    args = parser.parse_args()
    result = audit(args.state, args.chunk)
    require(result == json.loads(RESULT.read_bytes()), "changed snapshot results")
    print(json.dumps(result, indent=2))
