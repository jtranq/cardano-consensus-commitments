"""Recover election inputs from the pinned Conway SnapShot codec, without PoolDistr."""

from collections import Counter
from fractions import Fraction
from hashlib import sha256
from io import BytesIO
from struct import Struct

import cbor2

from independent_v2 import check, width, word

POINT = Struct(">QQ")
LENGTH = Struct(">Q")


def read_exact(stream, size):
    data = stream.read(size)
    check(len(data) == size, "truncated ledger snapshot")
    return data


def pairs(stream, decoder):
    """Iterate a CBOR map, including indefinite maps, without coalescing duplicate keys."""
    initial = read_exact(stream, 1)[0]
    check(160 <= initial <= 187 or initial == 191, "expected ledger map")
    count = initial & 31
    if count == 31:
        while True:
            if read_exact(stream, 1) == b"\xff":
                return
            stream.seek(-1, 1)
            yield decoder.decode(), decoder.decode()
    if count > 23:
        count = int.from_bytes(read_exact(stream, 1 << (count - 24)), "big")
    for _ in range(count):
        yield decoder.decode(), decoder.decode()


def snapshot(raw):
    """Consume [ActiveStake, StakePoolsSnapShot] with eleven-field pool registrations."""
    stream = BytesIO(raw)
    check(read_exact(stream, 1) == b"\x82", "wrong snapshot version")
    decoder = cbor2.CBORDecoder(stream)
    amounts, counts = Counter(), Counter()
    seen = set()
    for credential, delegated in pairs(stream, decoder):
        check(type(credential) is list and len(credential) == 2
              and type(credential[0]) is int and credential[0] in (0, 1), "credential kind")
        key = bytes([credential[0]]) + width(credential[1], 28)
        check(key not in seen, "duplicate credential")
        seen.add(key)
        check(type(delegated) is list and len(delegated) == 2, "delegated balance")
        balance, pool = delegated
        word(balance)
        check(balance > 0, "nonpositive active stake")
        width(pool, 28)
        amounts[pool] += balance
        counts[pool] += 1
    credentials = len(seen)
    del seen
    total = sum(amounts.values())
    word(total)
    denominator = max(1, total)
    registrations, rows = set(), {}
    for pool, fields in pairs(stream, decoder):
        width(pool, 28)
        check(pool not in registrations, "duplicate pool")
        registrations.add(pool)
        check(type(fields) is list and len(fields) == 11, "wrong stake pool layout")
        # A delegate with a zero balance is absent from ActiveStake. The
        # snapshot's delegator count still determines eligibility in this era.
        number = fields[9]
        word(number)
        check(number >= counts[pool], "more balances than delegators")
        vrf = width(fields[4])
        amount = amounts[pool]
        word(fields[0])
        check(fields[0] == amount and type(fields[1]) is Fraction
              and fields[1] == Fraction(amount, denominator), "wrong snapshot summary")
        if number:
            rows[pool] = amount, vrf
    check(not stream.read(1), "trailing ledger snapshot bytes")
    check(amounts.keys() <= rows.keys(), "delegation outside registration set")
    summary = dict(credentials=credentials, registrations=len(registrations),
                   included=len(rows), zero=sum(v[0] == 0 for v in rows.values()),
                   stake=total, bytes=len(raw), sha256=sha256(raw).hexdigest())
    return rows, summary


def boundary(stream, slot, epoch):
    check(POINT.unpack(read_exact(stream, POINT.size)) == (slot, epoch), "wrong ledger point")
    tables, summaries = [], []
    for _ in range(2):
        size, = LENGTH.unpack(read_exact(stream, LENGTH.size))
        check(0 < size <= 1 << 30, "snapshot exceeds diagnostic reader limit")
        table, summary = snapshot(read_exact(stream, size))
        tables.append(table)
        summaries.append(summary)
    return tables, dict(current=summaries[0], forecast=summaries[1])
