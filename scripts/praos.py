"""Streaming v2 Conway Praos reference. An authenticated checkpoint is mandatory."""

import argparse
from dataclasses import dataclass, replace
from fractions import Fraction
from hashlib import blake2b
from pathlib import Path
from types import MappingProxyType

import cbor2

from praos_crypto import ed25519, h, kes, leader, require, u64, vrf
from verify_v2 import Anchor, open_roots, verify_pool

DOMAIN = b"cardano-commitments/praos-checkpoint/1\0"
PRIVATE = 20261228
MAX_FRAME = 8192


def uint(n, bits=64):
    require(type(n) is int and 0 <= n < 1 << bits, "unsigned integer")
    return n


def fixed(b, size=32):
    require(type(b) is bytes and len(b) == size, "byte width")
    return b


def array(xs, size):
    require(type(xs) is list and len(xs) == size, "record length")
    return xs


def decode(raw):
    require(type(raw) is bytes, "expected CBOR bytes")
    obj = cbor2.loads(raw)
    require(cbor2.dumps(obj, canonical=True) == raw, "noncanonical or trailing CBOR")
    return obj


def mix(a, b):
    return h(a + b) if a and b else a or b


def issuer(body):
    return blake2b(body[3], digest_size=28).digest()


@dataclass(frozen=True)
class Rules:
    magic: int
    genesis: bytes
    start_epoch: int
    first_slot: int
    length: int
    k: int
    f: Fraction
    period: int
    evolutions: int
    # One (era, enacted major, max header, max body) per covered epoch.
    views: tuple

    @property
    def window(self):
        return -(-4 * self.k * self.f.denominator // self.f.numerator)

    def epoch(self, slot):
        require(slot >= self.first_slot, "before schedule")
        return self.start_epoch + (slot - self.first_slot) // self.length

    def boundary(self, epoch):
        return self.first_slot + (epoch - self.start_epoch + 1) * self.length

    def view(self, epoch):
        i = epoch - self.start_epoch
        require(0 <= i < len(self.views), "rule horizon")
        era, major, header, body = self.views[i]
        require(era == "Conway" and major in (9, 10), "unsupported era or ledger version")
        return uint(header, 16), uint(body, 32)


def header(raw, rules, extended=True):
    require(type(raw) is bytes and 0 < len(raw) < 65536, "header length")
    b, sig = array(decode(raw), 2)
    array(b, 11 if extended else 10)
    height, slot, parent, cold, key, cert, size, body_hash, oc, pv = b[:10]
    uint(height)
    epoch = rules.epoch(uint(slot))
    max_header, max_body = rules.view(epoch)
    require(len(raw) <= max_header and uint(size, 32) <= max_body, "envelope size")
    if parent is not None:
        fixed(parent)
    fixed(cold)
    fixed(key)
    fixed(body_hash)
    out, pi = array(cert, 2)
    fixed(out, 64)
    fixed(pi, 80)
    hot, n, start, tau = array(oc, 4)
    fixed(hot)
    uint(n)
    uint(start)
    fixed(tau, 64)
    major, minor = array(pv, 2)
    require(2 <= uint(major) <= 12, "unsupported signing codec")
    uint(minor, 32)
    if extended:
        fixed(b[10])
    return b, fixed(sig, 448), epoch


@dataclass(frozen=True)
class Chain:
    height: int
    slot: int
    tip: bytes | None
    epoch: int
    eta: bytes
    evolving: bytes
    candidate: bytes
    lab: bytes
    previous_lab: bytes
    counters: MappingProxyType

    def tick(self, epoch):
        if epoch == self.epoch:
            return self
        require(epoch == self.epoch + 1, "epoch gap")
        return replace(self, epoch=epoch, eta=mix(self.candidate, self.previous_lab),
                       previous_lab=self.lab)


def extend(chain, rules, raw, b, sig, epoch, weight):
    """Praos kernel. Only call after binding issuer and weight to the prior view."""
    require(b[0] == chain.height + 1 and b[1] > chain.slot and b[2] == chain.tip, "ancestry")
    state = chain.tick(epoch)
    slot = b[1]
    pool = issuer(b)
    hot, n, start, tau = b[8]
    period = slot // rules.period - start
    require(0 <= period < rules.evolutions, "KES lifetime")
    ed25519(b[3], tau, hot + u64(n) + u64(start), "OCert signature")
    kes(hot, period, sig, cbor2.dumps(b))
    old = state.counters.get(pool, 0)
    require(old <= n <= ((old + 1) % 2**64), "OCert counter")
    output, proof = b[5]
    vrf(b[4], proof, output, slot, state.eta)
    require(leader(int.from_bytes(h(b"L" + output), "big"), weight, rules.f), "leader")
    evolving = mix(state.evolving, h(h(b"N" + output)))
    candidate = state.candidate
    if slot + rules.window < rules.boundary(epoch):
        candidate = evolving
    counters = state.counters
    if counters.get(pool) != n:
        counters = MappingProxyType({**counters, pool: n})
    return Chain(b[0], slot, h(raw), epoch, state.eta, evolving, candidate,
                 b[2] or b"", state.previous_lab, counters)


@dataclass(frozen=True)
class State:
    rules: Rules
    chain: Chain
    anchor: Anchor
    tx: bytes
    active: bytes
    forecast: bytes
    checkpoint_epoch: int

    def step(self, packet, *, assume_valid_forecasts=False):
        """No mutation. Save this object to roll back or to try another child."""
        require(len(packet) <= MAX_FRAME, "frame size")
        raw, amount, path, tx, future = array(decode(packet), 5)
        b, sig, epoch = header(raw, self.rules)
        role = epoch - self.chain.epoch
        require(role in (0, 1), "epoch gap")
        require(epoch <= self.checkpoint_epoch + 1 or assume_valid_forecasts is True,
                "issuer distribution beyond checkpoint coverage")
        require(type(path) is bytes and 25 <= len(path) <= 2073 and path[0] == role, "pool role")
        opposite = self.active if role else self.forecast
        proof = dict(txRoot=self.tx.hex(), otherRoot=opposite.hex(), opening=path.hex())
        total = int.from_bytes(path[9:17], "big")
        weight = verify_pool(self.anchor, epoch, issuer(b).hex(), h(b[4]).hex(),
                             uint(amount), total, proof)
        active = self.forecast if role else self.active
        if role:
            fixed(future)
        else:
            require(future is None, "unexpected forecast")
            future = self.forecast
        anchor = authenticate(self.rules, b, epoch, tx, active, future)
        chain = extend(self.chain, self.rules, raw, b, sig, epoch, weight)
        return State(self.rules, chain, anchor, tx, active, future, self.checkpoint_epoch)


def authenticate(rules, b, epoch, tx, active, forecast):
    anchor = Anchor(rules.magic, b[1], epoch, b[10].hex())
    open_roots(anchor, dict(txRoot=fixed(tx).hex(), current=fixed(active).hex(),
                            next=fixed(forecast).hex()))
    return anchor


def bootstrap(encoded, expected):
    """Expected digest comes from the caller's trust anchor, never the peer."""
    require(h(DOMAIN + encoded) == fixed(expected), "checkpoint digest")
    config, raw, tx, active, forecast, nonces, entries = array(decode(encoded), 7)
    magic, genesis, epoch, first, length, k, num, den, period, limit, views = array(config, 11)
    require(uint(magic, 32) == PRIVATE, "v2 activation")
    require(0 < uint(num) * 2 <= uint(den) and uint(k) and uint(period)
            and 0 < uint(limit) <= 64 and uint(length), "network constants")
    require(type(views) is list and views, "missing ledger views")
    schedule = tuple(tuple(array(view, 4)) for view in views)
    for _, major, _, _ in schedule:
        uint(major)
    rules = Rules(magic, fixed(genesis), uint(epoch), uint(first), length, k,
                  Fraction(num, den), period, limit, schedule)
    b, _, current = header(raw, rules)
    for value in array(nonces, 4):
        require(type(value) is bytes and len(value) in (0, 32), "nonce")
    eta, evolving, candidate, previous_lab = nonces
    require(type(entries) is list, "counter table")
    counters = {}
    for row in entries:
        key, n = array(row, 2)
        require(fixed(key, 28) not in counters, "duplicate counter")
        counters[key] = uint(n)
    chain = Chain(b[0], b[1], h(raw), current, eta, evolving, candidate,
                  b[2] or b"", previous_lab, MappingProxyType(counters))
    anchor = authenticate(rules, b, current, tx, active, forecast)
    return State(rules, chain, anchor, tx, active, forecast, current)


def stream(state, source, *, assume_valid_forecasts=False):
    while prefix := source.read(4):
        n = int.from_bytes(fixed(prefix, 4), "big")
        require(0 < n <= MAX_FRAME, "frame length")
        state = state.step(fixed(source.read(n), n), assume_valid_forecasts=assume_valid_forecasts)
    return state


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("checkpoint", type=Path)
    cli.add_argument("frames", type=Path)
    cli.add_argument("--digest", required=True, help="independently authenticated checkpoint digest")
    cli.add_argument("--assume-valid-forecasts", action="store_true",
                     help="allow issuer distributions derived from post-checkpoint headers")
    args = cli.parse_args()
    try:
        state = bootstrap(args.checkpoint.read_bytes(), bytes.fromhex(args.digest))
        with args.frames.open("rb") as source:
            tip = stream(state, source, assume_valid_forecasts=args.assume_valid_forecasts).chain
        scope = ("conditional on later forecasts" if tip.epoch > state.checkpoint_epoch + 1
                 else "using checkpoint issuer roots")
        print(f"Header-valid {scope}: {tip.height} {tip.slot} {tip.tip.hex()}")
    except (ValueError, TypeError, OSError, RecursionError, cbor2.CBORDecodeError) as exc:
        cli.exit(1, f"Rejected stream: {exc}\n")
