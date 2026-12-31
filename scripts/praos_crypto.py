"""Verification only. Cardano draft-03 VRF, Sum6KES and the ledger's E34 leader test."""

import ctypes as C
from functools import lru_cache
from hashlib import sha512

from verify_v1 import digest as h, u64


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sodium():
    # Prefer the same draft-03 implementation as cardano-node.
    for name in ("libsodium.so", "libsodium.so.23", "libsodium.so.26", "libsodium.dylib"):
        try:
            lib = C.CDLL(name)
        except OSError:
            continue
        require(lib.sodium_init() >= 0, "sodium_init")
        return lib
    raise RuntimeError("install libsodium with ed25519 core or Cardano VRF support")


LIB = sodium()
NATIVE = getattr(LIB, "crypto_vrf_ietfdraft03_verify", None)
BACKEND = "cardano-draft03" if NATIVE else "libsodium-ed25519-core"


def point(fn, *args):
    out = C.create_string_buffer(32)
    require(fn(out, *args) == 0, "VRF point")
    return out.raw


def draft03(key, proof, msg):
    """Public verification via libsodium primitives on a stock Debian system.

    Strict subset for ordinary prime-order keys and canonical proof scalars.
    Fail closed on exceptional points or scalars rejected by libsodium.
    """
    gamma, challenge, response = proof[:32], proof[32:48], proof[48:]
    scalar = challenge + bytes(16)
    reduced = C.create_string_buffer(32)
    LIB.crypto_core_ed25519_scalar_reduce(reduced, response + bytes(32))
    require(reduced.raw == response, "VRF scalar")
    seed = bytearray(sha512(b"\x04\x01" + key + msg).digest()[:32])
    seed[-1] &= 127
    hashed = point(LIB.crypto_core_ed25519_from_uniform, bytes(seed))
    mul = LIB.crypto_scalarmult_ed25519_noclamp
    sub = LIB.crypto_core_ed25519_sub
    u = point(sub, point(LIB.crypto_scalarmult_ed25519_base_noclamp, response),
              point(mul, scalar, key))
    v = point(sub, point(mul, response, hashed), point(mul, scalar, gamma))
    transcript = b"\x04\x02" + hashed + gamma + u + v
    require(sha512(transcript).digest()[:16] == challenge, "VRF proof")
    return sha512(b"\x04\x03" + point(mul, (8).to_bytes(32, "little"), gamma)).digest()


def vrf(key, proof, output, slot, nonce):
    require(all(type(x) is bytes for x in (key, proof, output, nonce))
            and (len(key), len(proof), len(output)) == (32, 80, 64)
            and len(nonce) in (0, 32), "VRF widths")
    msg = h(u64(slot) + nonce)
    if NATIVE:
        buf = C.create_string_buffer(64)
        require(NATIVE(buf, key, proof, msg, C.c_ulonglong(len(msg))) == 0, "VRF proof")
        beta = buf.raw
    else:
        beta = draft03(key, proof, msg)
    require(beta == output, "VRF output")


def ed25519(key, signature, message, reason):
    require(len(key) == 32 and len(signature) == 64, reason)
    require(LIB.crypto_sign_verify_detached(
        signature, message, C.c_ulonglong(len(message)), key) == 0, reason)


def kes(hot, period, signature, message):
    require(0 <= period < 64 and len(signature) == 448, "KES period or width")
    # Wire order is leaf signature, then verification-key pairs from leaf to root.
    for i in reversed(range(6)):
        pair = signature[64 * (i+1):64 * (i+2)]
        require(h(pair) == hot, "KES path")
        hot = pair[32:] if (period >> i) & 1 else pair[:32]
    ed25519(hot, signature[:64], message, "KES leaf")


# Data.Fixed E34. Keep the intermediate floors of Ledger.NonIntegral.
ONE = 10**34
EPS = ONE // 10**24
LIMIT = 1 << 256


@lru_cache(maxsize=16)
def log_complement(f):
    """ln'(1-f) for the supported range 0 < f <= 1/2 (findE gives -1)."""
    require(0 < f <= 1/2, "unsupported f")
    term = e = ONE
    for i in range(1, 1000):
        term //= i
        if term < EPS:
            break
        e += term
    complement = ONE - f.numerator * ONE // f.denominator
    x = complement * ONE // (ONE * ONE // e) - ONE
    a0, b0, a1, b1 = ONE, 0, 0, ONE
    previous = None
    for i in range(1, 1001):
        a = x if i == 1 else (i // 2)**2 * x
        a0, a1 = a1, i * a1 + a * a0 // ONE
        b0, b1 = b1, i * b1 + a * b0 // ONE
        value = a1 * ONE // b1
        if previous is not None and abs(value - previous) < EPS:
            return value - ONE
        previous = value
    raise ValueError("ln' convergence")


def leader(value, weight, f):
    require(0 <= value < LIMIT and 0 <= weight <= 1, "leader inputs")
    if f == 1:
        return True
    sigma = weight.numerator * ONE // weight.denominator
    x = -sigma * log_complement(f) // ONE
    cmp = LIMIT * ONE // (LIMIT - value)
    term, acc = x, ONE
    for divisor in range(2, 1002):
        acc += term
        term = (term * x // ONE) // divisor
        if cmp >= acc + 3 * term:
            return False
        if cmp < acc - 3 * term:
            return True
    return False
