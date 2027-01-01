"""Build the v2 research trees from exact ledger pool rows in any input order."""

from hashlib import blake2b
import struct


def h(data):
    return blake2b(data, digest_size=32).digest()


def word(value):
    if type(value) is not int or not 0 <= value < 2**64:
        raise ValueError("expected unsigned 64-bit integer")
    return struct.pack(">Q", value)


def fixed(value, size):
    if type(value) is not bytes or len(value) != size:
        raise ValueError("incorrect key or digest width")
    return value


class Distribution:
    def __init__(self, entries):
        rows = {}
        for pool, amount, vrf in entries:
            fixed(pool, 28)
            fixed(vrf, 32)
            word(amount)
            if pool in rows:
                raise ValueError("duplicate pool")
            rows[pool] = (amount, vrf)
        self.total = sum(amount for amount, _ in rows.values())
        self.index = {pool: i for i, pool in enumerate(sorted(rows))}
        self.entries = rows
        self.meta = word(len(rows)) + word(self.total)
        level = [
            h(b"\x10" + word(i) + pool + word(rows[pool][0]) + rows[pool][1])
            for pool, i in self.index.items()
        ]
        self.levels = []
        while len(level) > 1:
            self.levels.append(level)
            paired = [h(b"\x11" + a + b) for a, b in zip(level[::2], level[1::2])]
            if len(level) % 2:
                paired.append(level[-1])
            level = paired
        self.root = h(b"\x12" + self.meta + word(max(1, self.total)) + b"".join(level))

    def opening(self, pool, role):
        if type(role) is not int or role not in (0, 1) or pool not in self.index:
            raise ValueError("no such pool or epoch")
        i = self.index[pool]
        path = bytearray(bytes([role]) + self.meta + word(i))
        for level in self.levels:
            if (i ^ 1) < len(level):
                path.extend(level[i ^ 1])
            i >>= 1
        return path.hex()


def consensus(epoch, current, following):
    return h(b"\x13" + word(epoch) + b"\x00" + fixed(current, 32) + b"\x01" + fixed(following, 32))


def combine(network, slot, epoch, tx, elections):
    if type(network) is not int or not 0 <= network < 2**32:
        raise ValueError("invalid network magic")
    return h(
        b"\0cardano-commitments/v2"
        + word(network)
        + word(slot)
        + word(epoch)
        + b"\1"
        + fixed(tx, 32)
        + b"\2"
        + fixed(elections, 32)
    )


def pool_proof(tx, current, following, pool, role):
    if type(role) is not int or role not in (0, 1):
        raise ValueError("unknown role")
    trees = (current, following)
    return dict(
        txRoot=fixed(tx, 32).hex(),
        otherRoot=trees[1 - role].root.hex(),
        opening=trees[role].opening(pool, role),
    )
