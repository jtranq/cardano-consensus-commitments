"""Verify a compact v1 path against the caller's expected root and claim."""

import argparse
from hashlib import blake2b
import json
from pathlib import Path
import re


def require(condition):
    if not condition:
        raise ValueError("invalid v1 opening or claim")


def digest(data):
    return blake2b(data, digest_size=32).digest()


def raw(value, size):
    require(type(value) is str and len(value) == 2 * size and re.fullmatch("[0-9a-fA-F]+", value))
    return bytes.fromhex(value)


def u64(value):
    require(type(value) is int and 0 <= value < 2**64)
    return value.to_bytes(8, "big")


def index_key(index):
    encoded = u64(index)
    if index < 24:
        key = encoded[-1:]
    else:
        width = next(n for n in (1, 2, 4, 8) if index < 1 << (8 * n))
        key = bytes([23 + width.bit_length()]) + encoded[-width:]
    return bytes(n for octet in key for n in (octet >> 4, octet & 15))


def branch_child(node, digit):
    # Exact byte prefixes enforce definite CBOR and shortest encodings.
    pos = 3
    children = {}
    for i in range(16):
        if node[pos : pos + 1] == b"\xf6":
            pos += 1
        else:
            require(node[pos : pos + 2] == b"\x58\x20")
            children[i] = node[pos + 2 : pos + 34]
            pos += 34
    require(pos == len(node) and len(children) >= 2 and digit in children)
    return children[digit]


def transaction(index, tx_id, nodes):
    key = index_key(index)
    require(type(nodes) is list and 1 <= len(nodes) <= len(key) + 1)
    expected = None
    after_extension = False
    for i, encoded in enumerate(nodes):
        require(type(encoded) is str and len(encoded) <= 1094)
        node = raw(encoded, len(encoded) // 2)
        if i == 0:
            root = digest(node)
        else:
            require(digest(node) == expected)
        if node.startswith(b"\x82\x00\x90"):
            require(key)
            expected = branch_child(node, key[0])
            key = key[1:]
            after_extension = False
        elif node.startswith(b"\x83\x01") and len(node) >= 3:
            n = node[2] - 64
            require(not after_extension and 0 < n < len(key))
            require(len(node) == n + 37 and node[3 : 5 + n] == key[:n] + b"\x58\x20")
            key, expected, after_extension = key[n:], node[-32:], True
        else:
            require(not after_extension and i == len(nodes) - 1)
            require(node == bytes([131, 2, 64 + len(key)]) + key + b"\x58\x20" + tx_id)
            return root
    raise ValueError("missing transaction leaf")


def stake(index, pool_id, amount, total, opening, *, allow_zero_stake=False):
    require(type(opening) is str and 50 <= len(opening) <= 2 * (25 + 64 * 32))
    data = raw(opening, len(opening) // 2)
    require(data[0] == 4 and data[9:25] == u64(total) + u64(index))
    width = int.from_bytes(data[1:9], "big")
    value = digest(b"\x04" + u64(index) + pool_id + u64(amount))
    require(index < width and amount <= total)
    require(total > 0 or allow_zero_stake is True)
    pos = 25
    while width > 1:
        if index ^ 1 < width:
            sibling = data[pos : pos + 32]
            require(len(sibling) == 32)
            value = digest(b"\x05" + (sibling + value if index % 2 else value + sibling))
            pos += 32
        width = (width + 1) // 2
        index //= 2
    require(pos == len(data))
    return digest(b"\x06" + data[1:17] + value)


def verify(root, context, claim, proof, *, allow_zero_stake=False):
    """Return on success or raise ValueError. The proof never supplies its own context."""
    require(all(type(v) is dict for v in (context, claim, proof)))
    require(context.keys() == {"network", "slot", "epoch"})
    prefix = b"\x00cardano-commitments/v1" + b"".join(
        u64(context[k]) for k in ("network", "slot", "epoch")
    )
    require(context["network"] < 2**32)
    if claim.keys() == {"index", "txId"}:
        require(proof.keys() == {"stakeRoot", "nodes"})
        tx = transaction(claim["index"], raw(claim["txId"], 32), proof["nodes"])
        pools = raw(proof["stakeRoot"], 32)
    else:
        require(claim.keys() == {"index", "poolId", "amount", "total"})
        require(proof.keys() == {"txRoot", "opening"})
        tx = raw(proof["txRoot"], 32)
        pools = stake(
            claim["index"],
            raw(claim["poolId"], 28),
            claim["amount"],
            claim["total"],
            proof["opening"],
            allow_zero_stake=allow_zero_stake,
        )
    require(digest(prefix + b"\x01" + tx + b"\x02" + pools) == raw(root, 32))


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs))
    return obj


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("proof", type=Path)
    cli.add_argument("--root", required=True)
    for key in ("network", "slot", "epoch", "index"):
        cli.add_argument("--" + key, type=int, required=True)
    claim = cli.add_mutually_exclusive_group(required=True)
    claim.add_argument("--tx-id")
    claim.add_argument("--pool-id")
    cli.add_argument("--amount", type=int)
    cli.add_argument("--total", type=int)
    cli.add_argument(
        "--allow-zero-stake",
        action="store_true",
        help="accept zero-total membership only under the experimental zero-stake rule",
    )
    args = cli.parse_args()
    if args.tx_id is not None:
        if args.amount is not None or args.total is not None:
            cli.error("amount and total apply only to pools")
        expected = dict(index=args.index, txId=args.tx_id)
    else:
        if args.amount is None or args.total is None:
            cli.error("pool claims require --amount and --total in lovelace")
        expected = dict(
            index=args.index, poolId=args.pool_id, amount=args.amount, total=args.total
        )
    try:
        with args.proof.open("rb") as stream:
            data = stream.read(32769)
        require(len(data) <= 32768)
        proof = json.loads(data, object_pairs_hook=unique)
        verify(
            args.root,
            dict(network=args.network, slot=args.slot, epoch=args.epoch),
            expected,
            proof,
            allow_zero_stake=args.allow_zero_stake,
        )
    except (ValueError, OSError, RecursionError) as error:
        cli.exit(1, f"Rejected opening: {error}\n")
    print("Verified inclusion under the supplied v1 root.")


if __name__ == "__main__":
    main()
