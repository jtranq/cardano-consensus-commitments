"""Verify a v2 opening against an independently authenticated header commitment."""

import argparse
from dataclasses import dataclass
from fractions import Fraction
from hashlib import blake2b
import json
from pathlib import Path

from verify_v1 import digest, raw, transaction, u64, unique


def require(ok):
    if not ok:
        raise ValueError("invalid v2 proof or claim")


@dataclass(frozen=True)
class Anchor:
    network: int
    slot: int
    epoch: int
    root: str

    def check(self, tx, elections):
        prefix = (
            b"\x00cardano-commitments/v2" + u64(self.network) + u64(self.slot) + u64(self.epoch)
        )
        require(self.network < 2**32 and len(tx) == len(elections) == 32)
        require(digest(prefix + b"\x01" + tx + b"\x02" + elections) == raw(self.root, 32))


@dataclass(frozen=True)
class ElectionRoots:
    epoch: int
    current: bytes
    following: bytes

    def commitment(self):
        return digest(b"\x13" + u64(self.epoch) + b"\0" + self.current + b"\1" + self.following)


def open_roots(anchor, proof):
    """Open both distributions without downloading their entries."""
    require(type(proof) is dict and proof.keys() == {"txRoot", "current", "next"})
    roots = ElectionRoots(anchor.epoch, raw(proof["current"], 32), raw(proof["next"], 32))
    anchor.check(raw(proof["txRoot"], 32), roots.commitment())
    return roots


def check_successor(before, first, after, second):
    """Compare two caller-authenticated anchors. This cannot establish ancestry."""
    a = open_roots(before, first)
    b = open_roots(after, second)
    require(before.network == after.network and before.slot < after.slot)
    require(b.epoch == a.epoch + 1 and a.following == b.current)
    return b


def verify_pool(anchor, target, pool, vrf, amount, total, proof):
    """Verify one current or forecast pool and return its exact stake fraction."""
    require(type(proof) is dict and proof.keys() == {"txRoot", "otherRoot", "opening"})
    require(type(target) is int and 0 <= target < 2**64)
    u64(anchor.epoch)
    position = target - anchor.epoch
    require(position in (0, 1))
    path = proof["opening"]
    require(type(path) is str and 50 <= len(path) <= 2 * (25 + 64 * 32))
    data = raw(path, len(path) // 2)
    count = int.from_bytes(data[1:9], "big")
    index = int.from_bytes(data[17:25], "big")
    require(data[0] == position and data[9:17] == u64(total) and index < count)
    value = digest(b"\x10" + u64(index) + raw(pool, 28) + u64(amount) + raw(vrf, 32))
    require(amount <= total)
    offset = 25
    width = count
    while width > 1:
        if (index ^ 1) < width:
            sibling = data[offset : offset + 32]
            require(len(sibling) == 32)
            value = digest(b"\x11" + (sibling + value if index & 1 else value + sibling))
            offset += 32
        index //= 2
        width = (width + 1) // 2
    require(offset == len(data))
    denominator = max(1, total)
    opened = digest(b"\x12" + data[1:17] + u64(denominator) + value)
    other = raw(proof["otherRoot"], 32)
    pair = (other, opened) if position else (opened, other)
    anchor.check(raw(proof["txRoot"], 32), ElectionRoots(anchor.epoch, *pair).commitment())
    return Fraction(amount, denominator)


def issuer_weight(anchor, target, cold_key, vrf_key, amount, total, proof):
    """Bind the next epoch's issuer keys to a forecast. No VRF or KES check."""
    u64(anchor.epoch)
    require(target == anchor.epoch + 1)
    require(
        type(cold_key) is bytes and type(vrf_key) is bytes and len(cold_key) == len(vrf_key) == 32
    )
    pool = blake2b(cold_key, digest_size=28).hexdigest()
    return verify_pool(anchor, target, pool, digest(vrf_key).hex(), amount, total, proof)


def verify_tx(anchor, index, tx_id, proof):
    require(type(proof) is dict and proof.keys() == {"nodes", "elections"})
    anchor.check(transaction(index, raw(tx_id, 32), proof["nodes"]), raw(proof["elections"], 32))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("proof", type=Path)
    cli.add_argument("--root", required=True)
    for field in ("network", "slot", "epoch"):
        cli.add_argument("--" + field, type=int, required=True)
    command = cli.add_subparsers(dest="kind", required=True)
    command.add_parser("roots")
    tx = command.add_parser("transaction")
    tx.add_argument("--index", required=True, type=int)
    tx.add_argument("--tx-id", required=True)
    stake = command.add_parser("pool")
    for field in ("target-epoch", "amount", "total"):
        stake.add_argument("--" + field, type=int, required=True)
    stake.add_argument("--pool-id", required=True)
    stake.add_argument("--vrf-hash", required=True)
    args = cli.parse_args()
    try:
        with args.proof.open("rb") as stream:
            data = stream.read(32769)
        require(len(data) <= 32768)
        proof = json.loads(data, object_pairs_hook=unique)
        header = Anchor(args.network, args.slot, args.epoch, args.root)
        if args.kind == "transaction":
            verify_tx(header, args.index, args.tx_id, proof)
            print("Verified transaction inclusion.")
        elif args.kind == "pool":
            weight = verify_pool(
                header,
                args.target_epoch,
                args.pool_id,
                args.vrf_hash,
                args.amount,
                args.total,
                proof,
            )
            print("Verified pool weight", weight, "in epoch", args.target_epoch)
        else:
            opened = open_roots(header, proof)
            print("Current", opened.current.hex(), "next", opened.following.hex())
    except (ValueError, OSError, RecursionError) as error:
        cli.exit(1, f"Rejected opening: {error}\n")
