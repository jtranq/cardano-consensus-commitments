"""Inductive refinement of the branch cache against cold ledger recomputation.

This is a hand translation. The ledger laws and the selected parent are inputs.
No cryptographic property of the opaque digest function is assumed or tested.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path

import z3 as z

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ("formal/cache.py", "devnet/v2/Commitment.hs",
           "upstream/ledger.patch", "upstream/consensus.patch")
MAX_EPOCH = 2**64 - 1

Digest = z.DeclareSort("Digest")
Commit = z.Function("commit", z.IntSort(), z.IntSort(), z.IntSort(),
                    Digest, Digest, Digest, Digest)
Field = z.Datatype("Field")
Field.declare("absent")
Field.declare("present", ("digest", Digest))
Field = Field.create()

Cache = z.Datatype("Cache")
Cache.declare("empty")
Cache.declare("complete", ("epoch", z.IntSort()), ("active", Digest), ("future", Digest))
Cache.declare("promoted", ("at", z.IntSort()), ("current", Digest))
Cache = Cache.create()


def invariant(cache, epoch, active, future):
    """Unticked branch state. A partial pair must never escape block application."""
    return z.Or(cache == Cache.empty, cache == Cache.complete(epoch, active, future))


def prime(enabled, epoch, active, future):
    return z.If(enabled, Cache.complete(epoch, active, future), Cache.empty)


def promote(cache, previous, current):
    guarded = z.And(Cache.is_complete(cache), Cache.epoch(cache) == previous,
                    current > previous, current == previous + 1)
    return z.If(guarded, Cache.promoted(current, Cache.future(cache)), Cache.empty)


def roots(cache, epoch, active, future):
    hit = z.And(Cache.is_complete(cache), Cache.epoch(cache) == epoch)
    partial = z.And(Cache.is_promoted(cache), Cache.at(cache) == epoch)
    return (z.If(hit, Cache.active(cache), z.If(partial, Cache.current(cache), active)),
            z.If(hit, Cache.future(cache), future))


class Checks:
    def __init__(self):
        self.proofs = []
        self.controls = []

    @staticmethod
    def solve(name, formula, expected):
        solver = z.Solver()
        solver.set(timeout=10000)
        solver.add(formula)
        actual = solver.check()
        if actual != expected:
            detail = solver.model() if actual == z.sat else solver.reason_unknown()
            raise ValueError(f"{name}: wanted {expected}, got {actual} {detail}")

    def prove(self, name, premise, conclusion):
        self.solve(name + " reachable", premise, z.sat)
        self.solve(name, z.And(premise, z.Not(conclusion)), z.unsat)
        self.proofs.append(name)

    def witness(self, name, condition):
        self.solve(name, condition, z.sat)
        self.controls.append(name)


def check():
    tests = Checks()
    p, e, magic, slot = z.Ints("parent epoch magic slot")
    conway, dijkstra, boundary, body_ok = z.Bools("conway dijkstra boundary body_ok")
    enabled = z.And(magic == 20261228, z.Or(conway, dijkstra))
    a, b, x, y, tx, other = z.Consts("a b x y tx other", Digest)
    parent, arbitrary = z.Consts("parentCache arbitrary", Cache)
    supplied = z.Const("supplied", Field)

    # p is the ledger epoch after any era translation, before the chain tick.
    # The signal from isNewEpoch is deliberately left unconstrained.
    domain = z.And(0 <= p, p <= e, e <= MAX_EPOCH, 0 <= slot, slot <= MAX_EPOCH,
                   0 <= magic, magic < 2**32, z.Not(z.And(conway, dijkstra)))
    valid = invariant(parent, p, a, b)
    stable = z.Implies(e == p, z.And(a == x, b == y))
    adjacent = z.Implies(e == p + 1, b == x)
    laws = z.And(domain, valid, stable, adjacent)
    tests.prove("cold-start-or-discard", domain, invariant(Cache.empty, p, a, b))
    tests.prove("snapshot-or-translation-prime", domain,
                invariant(prime(enabled, p, a, b), p, a, b))
    # Ancestor and removed tip may be at the same epoch with different roots.
    restore = z.Bool("restoreAncestor")
    tests.prove("rollback-ancestor-or-discard", z.And(domain, valid, b != other),
                invariant(z.If(restore, parent, Cache.empty), p, a, b))

    promoted = promote(parent, p, e)
    ticked = z.If(boundary, promoted, parent)
    current, future = roots(ticked, e, x, y)
    correct = z.And(current == x, future == y)
    tests.prove("same-epoch", z.And(laws, e == p), correct)
    tests.prove("direct-promotion", z.And(laws, e == p + 1, boundary,
                                         Cache.is_complete(parent)),
                z.And(correct, ticked == Cache.promoted(e, x)))
    tests.prove("gap-recompute", z.And(laws, e > p + 1), correct)
    tests.prove("no-wrap", z.And(p == MAX_EPOCH, e == 0),
                promote(arbitrary, p, e) == Cache.empty)
    tests.prove("wrong-source-never-promoted",
                z.And(domain, e == p + 1, Cache.is_complete(arbitrary),
                      Cache.epoch(arbitrary) != p),
                promote(arbitrary, p, e) == Cache.empty)
    stale = z.Or(z.And(Cache.is_complete(arbitrary), Cache.epoch(arbitrary) != e),
                 z.And(Cache.is_promoted(arbitrary), Cache.at(arbitrary) != e))
    fresh_a, fresh_b = roots(arbitrary, e, x, y)
    tests.prove("stale-epoch-read", z.And(domain, stale), z.And(fresh_a == x, fresh_b == y))
    tests.prove("all-ticks", laws, correct)

    # The cold rule and the optimized producer/validator compare optional fields.
    cold = Field.present(Commit(magic, slot, e, tx, x, y))
    reference = z.If(enabled, cold, Field.absent)
    optimized = z.If(enabled, Field.present(Commit(magic, slot, e, tx, current, future)),
                     Field.absent)
    accepted = z.And(body_ok, supplied == optimized)
    child = prime(enabled, e, current, future)  # prepare is identity
    selected = z.If(accepted, child, parent)
    tests.prove("forge-equals-cold", laws, optimized == reference)
    tests.prove("apply-and-reapply-decision", laws,
                accepted == z.And(body_ok, supplied == reference))
    tests.prove("successful-step", z.And(laws, accepted),
                z.And(invariant(selected, e, x, y), Cache.is_complete(selected) == enabled))
    tests.prove("early", z.And(laws, body_ok, z.Not(enabled), Field.is_present(supplied)),
                z.Not(accepted))
    tests.prove("missing", z.And(laws, body_ok, enabled, supplied == Field.absent),
                z.Not(accepted))
    tests.prove("unequal", z.And(laws, body_ok, enabled, Field.is_present(supplied),
                                supplied != cold), z.Not(accepted))
    tests.prove("rejection-preserves-parent", z.And(laws, z.Not(accepted)),
                z.And(selected == parent, invariant(selected, p, a, b)))

    # Deliberately violate one rule at a time. Each must expose a concrete
    # inconsistency in the inputs or decision, without comparing hash preimages.
    full = z.And(laws, enabled, parent == Cache.complete(p, a, b))
    fork = Cache.complete(p, a, other)
    tests.witness("reuse-removed-tip", z.And(full, p == e, other != b,
                                            roots(fork, e, x, y)[1] != y))
    tests.witness("promote-across-gap", z.And(full, e > p + 1,
                                              roots(Cache.promoted(e, b), e, x, y)[0] != x))
    tests.witness("break-adjacent-ledger-law",
                  z.And(domain, valid, stable, enabled, boundary, e == p + 1, current != x))
    lenient = z.And(body_ok, z.Or(supplied == Field.absent, supplied == optimized))
    tests.witness("accept-absent-after-activation", z.And(full, lenient, z.Not(accepted)))
    return dict(solver=z.get_version_string(),
                sources={f: sha256((ROOT / f).read_bytes()).hexdigest() for f in SOURCES},
                unsatNegations=tests.proofs, satControls=tests.controls)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    report = json.dumps(check(), indent=2) + "\n"
    if args.check and args.check.read_text() != report:
        raise SystemExit("Model results, solver or source binding changed. Review the translation.")
    print(report, end="")
