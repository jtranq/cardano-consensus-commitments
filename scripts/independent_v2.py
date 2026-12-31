"""Second CIP v2 implementation. Only Python, cbor2 and raw ledger data enter here."""

from collections import defaultdict
from fractions import Fraction
from hashlib import blake2b, sha256
from io import BytesIO
from struct import pack, unpack_from

import cbor2

STATE = "2f21c4722e88d2f6f22e4003e885c5fb653c93304b514f74213dced5474c6a59"


def check(predicate, message="invalid v2 data"):
    if not predicate:
        raise ValueError(message)


def digest(data):
    return blake2b(data, digest_size=32).digest()


def word(value):
    check(type(value) is int and 0 <= value < 1 << 64, "invalid u64")
    return pack(">Q", value)


def width(data, n=32):
    check(type(data) is bytes and len(data) == n, "wrong width")
    return data


def _delegations(data, offset):
    """Read the pinned snapshot's indefinite credential map without building it."""
    check(data[offset:offset+2] == b"\x82\xbf", "snapshot prefix")
    i = offset + 2
    balances = defaultdict(int)
    entries = 0
    while data[i] != 255:
        # Credential = [variant, hash28], value = [stake, delegated pool].
        check(data[i] == 130 and data[i+1] < 2 and data[i+2:i+4] == b"\x58\x1c"
              and data[i+32] == 130, "credential")
        i += 33
        amount = data[i]
        i += 1
        if amount >= 24:
            check(amount <= 27, "unsigned balance")
            size = 1 << (amount - 24)
            amount = int.from_bytes(data[i:i+size], "big")
            i += size
        check(data[i:i+2] == b"\x58\x1c", "delegate")
        balances[data[i+2:i+30]] += amount
        entries += 1
        i += 30
    return i + 1, balances, entries


def snapshot(data, offset):
    end, balances, count = _delegations(data, offset)
    # Only metadata from this SAME snapshot can select pools and VRF registrations.
    # A registered pool may have delegators but no positive balances.
    reader = BytesIO(data[end:end + 2**20])
    registrations = cbor2.load(reader)
    rows = {}
    for key, fields in registrations.items():
        check(len(fields) == 10, "snapshot pool layout")
        if fields[8] > 0:
            rows[key] = (balances.get(key, 0), width(fields[4]))
    total = sum(a for a, _ in rows.values())
    for key, (amount, _) in rows.items():
        fields = registrations[key]
        check(amount == fields[0] and fields[1] == Fraction(amount, max(total, 1)),
              "delegated balances disagree with pool summary")
    info = dict(credentialRows=count, registrations=len(registrations),
                outsidePoolMap=len(balances.keys() - rows.keys()), total=total,
                eligibleEntries=len(rows), zeroBalances=sum(a == 0 for a, _ in rows.values()))
    return rows, info, end + reader.tell()


def derive(data):
    """Offsets are only valid after hashing the complete epoch 639 state file."""
    check(sha256(data).hexdigest() == STATE, "wrong checkpoint")
    forecast, mark, following = snapshot(data, 251228680)
    active, current, end = snapshot(data, following)
    check(end == 432623241, "snapshot end")
    # Independent check against nesPd, never an input to the accumulation above.
    observed, total = cbor2.loads(data[613531490:])
    check(total == current["total"] and observed.keys() == active.keys(), "nesPd metadata")
    for pool, (coins, key) in active.items():
        check(observed[pool] == [Fraction(coins, total), coins, key], "nesPd row")
    return (active, forecast), dict(current=current, next=mark)


def pair(a, b):
    return digest(b"\x11" + a + b)


def leaf(i, key, amount, vrf):
    return digest(b"\x10" + word(i) + width(key, 28) + word(amount) + width(vrf))


def wrap(count, total, root):
    return digest(b"\x12" + word(count) + word(total) + word(max(1, total)) + root)


class Tree:
    """Split at the largest power of two strictly below n. No padded leaves."""

    def __init__(self, rows):
        keys = sorted(rows)
        self.size = len(keys)
        self.total = sum(rows[p][0] for p in keys)
        self.paths = {p: [] for p in keys}
        self.positions = dict(zip(keys, range(self.size)))

        def subtree(lo, size):
            if size == 1:
                key = keys[lo]
                return leaf(lo, key, *rows[key])
            mid = lo + (1 << ((size - 1).bit_length() - 1))
            left = subtree(lo, mid - lo)
            right = subtree(mid, lo + size - mid)
            for p in keys[lo:mid]:
                self.paths[p].append(right)
            for p in keys[mid:lo+size]:
                self.paths[p].append(left)
            return pair(left, right)

        self.root = wrap(self.size, self.total, subtree(0, self.size) if keys else b"")

    def prove(self, key, role):
        check(type(role) is int and role in (0, 1) and key in self.paths)
        return (pack(">BQQQ", role, self.size, self.total, self.positions[key])
                + b"".join(self.paths[key]))


def elections(epoch, active, forecast):
    return digest(b"\x13" + word(epoch) + b"\x00" + width(active) + b"\x01" + width(forecast))


def commitment(magic, slot, epoch, tx, state):
    check(magic < 2**32)
    return digest(b"\x00cardano-commitments/v2" + word(magic) + word(slot) + word(epoch)
                  + b"\x01" + width(tx) + b"\x02" + width(state))


def verify(context, target, key, vrf, amount, total, tx, other, proof):
    magic, slot, epoch, expected = context
    word(target)
    check(type(proof) is bytes and 25 <= len(proof) <= 2073)
    role, size, declared, index = unpack_from(">BQQQ", proof)
    check(role == target - epoch and role < 2 and index < size)
    word(total)
    check(declared == total and amount <= total)
    # Walk from root to leaf. Each subdivision contributes exactly one sibling.
    offset = 25
    directions = []
    start = 0
    count = size
    while count > 1:
        left = 1 << ((count - 1).bit_length() - 1)
        right = index >= start + left
        directions.append(right)
        if right:
            start += left
            count -= left
        else:
            count = left
    check(len(proof) == offset + 32 * len(directions))
    node = leaf(index, key, amount, vrf)
    for right in reversed(directions):
        peer = proof[offset:offset+32]
        node = pair(peer, node) if right else pair(node, peer)
        offset += 32
    opened = wrap(size, total, node)
    state = elections(epoch, other, opened) if role else elections(epoch, opened, other)
    check(commitment(magic, slot, epoch, tx, state) == width(expected))
    return Fraction(amount, max(total, 1))


def digits(index):
    word(index)
    return bytes(int(x, 16) for x in cbor2.dumps(index).hex())


def transactions(ids):
    """Materialize an ordinary hexary tree, then collapse unary chains."""
    root = {}
    paths = [[] for _ in ids]
    for index in range(len(ids)):
        cursor = root
        for digit in digits(index):
            cursor = cursor.setdefault(digit, {})
        cursor[None] = index

    def build(cursor):
        prefix = bytearray()
        while len(cursor) == 1 and None not in cursor:
            digit, cursor = next(iter(cursor.items()))
            prefix.append(digit)
        if None in cursor:
            index = cursor[None]
            raw = cbor2.dumps([2, bytes(prefix), width(ids[index])])
            paths[index].append(raw)
            return digest(raw), [index]
        members = []
        children = [None] * 16
        for digit, sub in cursor.items():
            children[digit], indices = build(sub)
            members.extend(indices)
        raw = cbor2.dumps([0, children])
        for i in members:
            paths[i].append(raw)
        if prefix:
            raw = cbor2.dumps([1, bytes(prefix), digest(raw)])
            for i in members:
                paths[i].append(raw)
        return digest(raw), members

    if not ids:
        return digest(b"\x80"), []
    top, _ = build(root)
    return top, [list(reversed(p)) for p in paths]


def verify_tx(context, index, txid, nodes, state):
    magic, slot, epoch, expected = context
    path = digits(index)
    check(type(nodes) is list and 1 <= len(nodes) <= len(path) + 1)
    required = None
    branch = False
    for i, raw in enumerate(nodes):
        check(type(raw) is bytes and 0 < len(raw) <= 547)
        if i == 0:
            check(commitment(magic, slot, epoch, digest(raw), state) == width(expected))
        else:
            check(digest(raw) == required)
        try:
            item = cbor2.loads(raw)
        except (cbor2.CBORDecodeError, RecursionError, TypeError, OverflowError) as exc:
            raise ValueError("bad CBOR") from exc
        check(type(item) is list and item and type(item[0]) is int)
        check(cbor2.dumps(item, canonical=True) == raw)
        if branch:
            check(item[0] == 0)
        branch = False
        if item[0] == 0:
            check(len(item) == 2 and type(item[1]) is list and len(item[1]) == 16 and path)
            present = [width(child) for child in item[1] if child is not None]
            check(len(present) >= 2)
            required, path = width(item[1][path[0]]), path[1:]
        elif item[0] == 1:
            check(len(item) == 3 and type(item[1]) is bytes and 0 < len(item[1]) < len(path))
            check(path.startswith(item[1]))
            path = path[len(item[1]):]
            required, branch = width(item[2]), True
        else:
            check(item == [2, path, width(txid)] and i + 1 == len(nodes))
            return
    raise ValueError("unterminated proof")
