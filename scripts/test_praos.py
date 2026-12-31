"""Synthetic fork signatures are created locally. VRF inputs come from the signed archives."""

from dataclasses import replace
from fractions import Fraction
from io import BytesIO
import json
from types import MappingProxyType
import unittest

import cbor2
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from election import Distribution, combine, consensus
from praos import DOMAIN, PRIVATE, bootstrap, h, header, issuer, stream, u64
from praos_crypto import LIMIT, leader, log_complement
from praos_replay import ARCHIVE, NONCE_640, archive, framed, history, network, private
from praos_checkpoint import FILE, historical_checkpoint


def flip(b):
    return bytes([b[0] ^ 1]) + b[1:]


def signing(seed):
    return Ed25519PrivateKey.from_private_bytes(h(seed))


def public(key):
    return key.public_key().public_bytes_raw()


COLD = signing(b"test-only issuer")
POOL = issuer([None, None, None, public(COLD)])
EMPTY = h(b"\x80")


def signed(template, parent, height, epoch, active, future, issue=0,
           hot=b"test A", start=0, period=0, edit=None):
    # Build a full test Sum6 tree. Only public verification-key pairs enter the proof.
    leaves = [signing(hot + u64(i)) for i in range(64)]
    level = list(map(public, leaves))
    index = period
    pairs = []
    while len(level) > 1:
        nodes = [a+b for a, b in zip(level[::2], level[1::2])]
        index //= 2
        pairs.append(nodes[index])
        level = list(map(h, nodes))
    cert = [level[0], issue, start, COLD.sign(level[0] + u64(issue) + u64(start))]
    b = cbor2.loads(template)[0][:10]
    b[:4] = [height, b[1], parent, public(COLD)]
    b[8] = cert
    b.append(combine(PRIVATE, b[1], epoch, EMPTY, consensus(epoch, active.root, future.root)))
    if edit:
        edit(b)
    sig = leaves[period].sign(cbor2.dumps(b)) + b"".join(pairs)
    return cbor2.dumps([b, sig])


def distribution(template, tiny=False):
    rows = [(POOL, 1, h(cbor2.loads(template)[0][4]))]
    if tiny:
        rows.append((bytes(28), 10**16, bytes(32)))
    return Distribution(rows)


def packet(raw, active, future=None):
    opening = bytes.fromhex(active.opening(POOL, int(future is not None)))
    return cbor2.dumps([raw, 1, opening, EMPTY, future.root if future else None])


def trusted(cp):
    return bootstrap(cp, h(DOMAIN + cp))


class PraosTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        trial = archive("network")
        cls.cp, cls.frames, _ = private(trial)
        cls.original = trusted(cls.cp)
        cls.raw = [cbor2.dumps(cbor2.loads(b[3:])) for b in trial["chain"]]
        cls.tree = distribution(cls.raw[0])
        cls.base = cls.scenario(cls.raw[0], cls.tree, cls.tree)

    @classmethod
    def scenario(cls, template, active, future):
        config, _, _, _, _, nonces, _ = cbor2.loads(cls.cp)
        raw = signed(template, None, 0, 0, active, future)
        return trusted(cbor2.dumps([config, raw, EMPTY, active.root, future.root,
                                    nonces, [[POOL, 0]]]))

    def child(self, parent, i=1, tree=None, **options):
        tree = tree or self.tree
        return packet(signed(self.raw[i], parent.chain.tip, parent.chain.height + 1,
                             0, tree, tree, **options), tree)

    def test_checkpoint_and_stream(self):
        digest = bytes.fromhex("a0fea3f3f75bd007e696582d82db6bfb56367df06a12b80ada499f933597c957")
        with self.assertRaisesRegex(ValueError, "checkpoint digest"):
            bootstrap(flip(self.cp), digest)
        data = b"".join(map(framed, self.frames))
        with self.assertRaisesRegex(ValueError, "beyond checkpoint coverage"):
            stream(bootstrap(self.cp, digest), BytesIO(data))
        final = stream(bootstrap(self.cp, digest), BytesIO(data), assume_valid_forecasts=True).chain
        self.assertEqual((final.slot, final.epoch, final.height), (614, 2, 129))
        self.assertEqual(final.tip.hex(), "d21a066cd0c86aadf40dea4b010fd5adcd83aa97a18c36e8b96a7ee42730a5cb")
        self.assertEqual(final.eta.hex(), "ee69a50d3c74c2558a67a440be08fb433bfb836972416f44e373f1742392e868")
        for bad in (data[:3], data[:120], b"\xff"*4, framed(self.frames[0] + b"\0")):
            with self.assertRaises(ValueError):
                stream(self.original, BytesIO(bad))

    def test_invalid_openings(self):
        raw, n, path, tx, future = cbor2.loads(self.frames[0])
        for wrong in (flip(path), path[:-1], path + bytes(32), path[:-1] + flip(path[-1:]),
                      path[:17] + bytes([255])*8 + path[25:]):
            with self.assertRaises(ValueError):
                self.original.step(cbor2.dumps([raw, n, wrong, tx, future]))
        for args in ([raw, n+1, path, tx, None], [raw, n, path, flip(tx), None],
                     [raw, n, path, tx, tx], [raw, True, path, tx, None]):
            with self.assertRaises(ValueError):
                self.original.step(cbor2.dumps(args))
        with self.assertRaises(ValueError):
            self.original.step(self.frames[-1])

    def test_signed_forks_counter_rollback(self):
        a = self.base.step(self.child(self.base, issue=1, hot=b"rotated"))
        b = self.base.step(self.child(self.base))
        self.assertNotEqual(a.chain.tip, b.chain.tip)
        self.assertEqual([s.chain.counters[POOL] for s in (self.base, a, b)], [0, 1, 0])
        on_a = self.child(a, 2, issue=1, hot=b"rotated")
        with self.assertRaisesRegex(ValueError, "ancestry"):
            b.step(on_a)
        with self.assertRaisesRegex(ValueError, "counter"):
            a.step(self.child(a, 2, issue=0))
        with self.assertRaisesRegex(ValueError, "counter"):
            b.step(self.child(b, 2, issue=2))
        self.assertEqual(a.step(on_a).chain.height, 2)
        # Discard a and its child. Replay from the common immutable checkpoint.
        again = self.base.step(self.child(self.base)).step(self.child(b, 2))
        self.assertEqual(again, b.step(self.child(b, 2)))
        self.assertEqual(again.chain.counters[POOL], 0)

    def test_rollback_across_both_boundaries(self):
        states = [self.original]
        for frame in self.frames:
            states.append(states[-1].step(frame, assume_valid_forecasts=True))
        for i in (0, 61, 62, 63, 128):
            state = states[i]
            for frame in self.frames[i:]:
                state = state.step(frame, assume_valid_forecasts=True)
            self.assertEqual(state, states[-1])

    def test_valid_signature_wrong_vrf_or_certificate(self):
        for reason, field, index in (("VRF (proof|point)", 5, 1), ("VRF output", 5, 0),
                                     ("OCert signature", 8, 3)):
            def edit(body):
                body[field][index] = flip(body[field][index])
            with self.assertRaisesRegex(ValueError, reason):
                self.base.step(self.child(self.base, edit=edit))
        tiny = distribution(self.raw[0], tiny=True)
        state = self.scenario(self.raw[0], tiny, tiny)
        with self.assertRaisesRegex(ValueError, "leader"):
            state.step(self.child(state, tree=tiny))

    def test_kes_paths_and_lifetime(self):
        with self.assertRaisesRegex(ValueError, "lifetime"):
            self.base.step(self.child(self.base, start=1))
        state = replace(self.base, rules=replace(self.base.rules, period=1, evolutions=4))
        with self.assertRaisesRegex(ValueError, "lifetime"):
            state.step(self.child(state, period=4))
        valid = self.child(state, start=1, period=3)
        self.assertEqual(state.step(valid).chain.slot, 4)
        for i in (0, 64, 447):
            data = cbor2.loads(valid)
            body, sig = cbor2.loads(data[0])
            data[0] = cbor2.dumps([body, sig[:i] + flip(sig[i:])])
            with self.assertRaisesRegex(ValueError, "KES"):
                state.step(cbor2.dumps(data))

    def test_freeze_envelope_and_horizon(self):
        msg = self.child(self.base)
        for length, frozen in ((123, True), (124, True), (125, False)):
            s = replace(self.base, rules=replace(self.base.rules, length=length))
            after = s.step(msg)
            self.assertEqual(after.chain.candidate == s.chain.candidate, frozen)
            self.assertNotEqual(s.chain.evolving, after.chain.evolving)
        for views in ((), (("Conway", 10, 100, 65536),), (("Conway", 10, 1100, 1),),
                      (("Dijkstra", 12, 1100, 65536),), (("Conway", 11, 1100, 65536),)):
            with self.assertRaises(ValueError):
                replace(self.base, rules=replace(self.base.rules, views=views)).step(msg)
        with self.assertRaises(ValueError):
            header(self.raw[0][:-1] + b"\0\0", self.base.rules)

    def test_authenticated_counter_absence(self):
        vacant = replace(self.base, chain=replace(self.base.chain, counters=MappingProxyType({})))
        vacant.step(self.child(vacant, issue=1))
        with self.assertRaisesRegex(ValueError, "counter"):
            vacant.step(self.child(vacant, issue=2))
        stale = replace(self.base, chain=replace(self.base.chain, counters=MappingProxyType({POOL: 1})))
        msg = self.child(self.base)
        self.base.step(msg)
        with self.assertRaisesRegex(ValueError, "counter"):
            stale.step(msg)

    def test_registered_vrf_rotation_and_false_forecast(self):
        # Two genuine proofs over the same nonce, from distinct historical VRF keys.
        # Embed them in synthetic signed private headers with a boundary between them.
        first, second = archive("mainnet")["headers"][:2]
        old, new = distribution(first), distribution(second)
        self.assertNotEqual(old.root, new.root)
        config = cbor2.loads(self.cp)[0]
        config[3] = 191116510
        config[10] = [["Conway", 9, 1100, 90112], ["Conway", 10, 1100, 90112]]
        root = signed(first, None, 0, 0, old, new, start=19111)
        state = trusted(cbor2.dumps([config, root, EMPTY, old.root, new.root,
                                    [NONCE_640, NONCE_640, NONCE_640, b""], [[POOL, 0]]]))
        chain = state.chain

        def next_block(forecast):
            return signed(second, chain.tip, 1, 1, new, forecast, issue=1,
                          hot=b"new hot", start=19111)
        valid = next_block(new)
        self.assertEqual(state.step(packet(valid, new, new)).active, new.root)

        def use_old_key(body):
            body[4] = cbor2.loads(first)[0][4]

        stale = signed(second, chain.tip, 1, 1, new, new, issue=1, start=19111, edit=use_old_key)
        with self.assertRaisesRegex(ValueError, "v2 proof"):
            state.step(packet(stale, new, new))
        with self.assertRaises(ValueError):
            state.step(packet(valid, new, old))
        # A fully eligible signer can commit to an invented next ledger view.
        false = distribution(second, tiny=True)
        fork = state.step(packet(next_block(false), new, false))
        self.assertEqual(fork.forecast, false.root)
        self.assertNotEqual(fork.chain.tip, state.step(packet(valid, new, new)).chain.tip)
        self.assertEqual(state.forecast, new.root)

    def test_reproduce_measurements(self):
        summary = json.loads((ARCHIVE / "summary.json").read_bytes())
        results = json.loads((FILE.parent / "replay.json").read_bytes())
        mainnet = archive("mainnet")
        before = cbor2.dumps(cbor2.loads(mainnet["last"][3:]))
        with self.assertRaisesRegex(ValueError, "checkpoint digest"):
            historical_checkpoint(flip(FILE.read_bytes()), before)
        with self.assertRaisesRegex(ValueError, "checkpoint position"):
            historical_checkpoint(FILE.read_bytes(), self.raw[0])
        actual = dict(private=network(archive("network")),
                      historical=history(mainnet, summary["mainnet"], trace_memory=False))
        for name, report in actual.items():
            for sample in results[name]:
                # Latency and process allocation vary. Check deterministic fields only.
                for field, value in report.items():
                    if field not in {"seconds", "p50_us", "p95_us", "python_bytes"}:
                        self.assertEqual(sample[field], value, field)
            if name == "private":
                self.assertEqual(report["python_bytes"]["tip"], summary["network"]["tip"])

    def test_fixed_point_edges(self):
        f = Fraction(1, 20)
        self.assertEqual(log_complement(f), -512932943875505334261962382072846)
        self.assertFalse(leader(0, Fraction(0), f))
        self.assertTrue(leader(0, Fraction(1), f))
        self.assertFalse(leader(LIMIT - 1, Fraction(1), f))
        self.assertTrue(leader(LIMIT - 1, Fraction(0), Fraction(1)))


if __name__ == "__main__":
    unittest.main()
