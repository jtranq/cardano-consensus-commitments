"""Extract the final HeaderState from the pinned Amaru epoch 639 state stream."""

from hashlib import sha256
from pathlib import Path
import sys
from types import MappingProxyType

import cbor2

from praos import Chain, fixed, h, require, uint

STATE = "2f21c4722e88d2f6f22e4003e885c5fb653c93304b514f74213dced5474c6a59"
SUFFIX = "70af3e5df272b48c86ac0699d1e24f34de7ad77f6b75bde48441655bb134b12b"
SIZE = 106422
FILE = Path(__file__).resolve().parents[1] / "results/praos/epoch639.cbor"


def extract(source):
    digest = sha256()
    tail = b""
    while chunk := source.read(1 << 20):
        digest.update(chunk)
        tail = (tail + chunk)[-SIZE:]
    require(digest.hexdigest() == STATE and sha256(tail).hexdigest() == SUFFIX,
            "wrong epoch 639 state")
    return tail


def historical_checkpoint(encoded, before):
    require(sha256(encoded).hexdigest() == SUFFIX, "historical checkpoint digest")
    [[era, [slot, tip, height]]], eras = cbor2.loads(encoded)
    parent = cbor2.loads(before)[0]
    require(era == 6 and slot == 191116786 and [height, slot] == parent[:2]
            and h(before) == tip and len(eras) == 7, "checkpoint position")
    _, (version, fields) = eras[-1]
    last, counters, evolving, candidate, eta, _, lab, previous = fields
    require(version == 0 and last == [1, slot] and len(counters) == 3391, "Praos state")
    for pool, n in counters.items():
        fixed(pool, 28)
        uint(n)

    def nonce(pair):
        require(pair[0] == 1, "unexpected neutral nonce")
        return fixed(pair[1])

    require(nonce(lab) == parent[2], "checkpoint LAB")
    return Chain(height, slot, tip, 639, nonce(eta), nonce(evolving), nonce(candidate),
                 nonce(lab), nonce(previous), MappingProxyType(counters))


if __name__ == "__main__":
    sys.stdout.buffer.write(extract(sys.stdin.buffer))
