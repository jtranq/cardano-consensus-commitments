"""Exercise the review corpus in Python and optionally in the pinned Haskell library."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from review_vectors import generate, VECTORS, zero_stake_vectors
from verify_v1 import index_key, unique, verify


def load(name):
    return json.loads((VECTORS / (name + ".json")).read_bytes(), object_pairs_hook=unique)


def checks():
    txs = {t["name"]: t for t in load("transactions")}
    pools = {s["name"]: s for s in load("stakes")}
    for parent in load("contexts"):
        t, p = txs[parent["transactions"]], pools[parent["stake"]]
        for path in t["paths"]:
            index = path["index"]
            yield (
                True,
                dict(
                    root=parent["root"],
                    context=parent["context"],
                    claim=dict(index=index, txId=t["ids"][index]),
                    proof=dict(stakeRoot=p["root"], nodes=path["nodes"]),
                ),
            )
        for index, (key, opening) in enumerate(zip(sorted(p["pools"]), p["paths"], strict=True)):
            yield (
                True,
                dict(
                    root=parent["root"],
                    context=parent["context"],
                    claim=dict(index=index, poolId=key, amount=p["pools"][key], total=p["total"]),
                    proof=dict(txRoot=t["root"], opening=opening),
                ),
            )
    for case in load("invalid"):
        yield False, case["request"]


def context(item):
    return [item["context"][k] for k in ("network", "slot", "epoch")]


def pool_commands(tree):
    rows = [v for k in sorted(tree["pools"]) for v in (k, tree["pools"][k])]
    if not rows:
        yield ["pool", 0, tree["total"]], [tree["root"]]
    for i, path in enumerate(tree["paths"]):
        yield ["pool", i, tree["total"], *rows], [tree["root"], path]


def haskell_cases():
    txs = {t["name"]: t for t in load("transactions")}
    pools = {s["name"]: s for s in load("stakes")}
    for t in txs.values():
        for path in t["paths"] or [dict(index=0, nodes=[])]:
            yield ["tx", path["index"], *t["ids"]], [t["root"], *path["nodes"]]
    for tree in pools.values():
        yield from pool_commands(tree)

    for item in load("contexts"):
        tx = txs[item["transactions"]]["root"]
        pool = pools[item["stake"]]["root"]
        yield [*context(item), "parent", tx, pool], [item["root"]]
    for ok, item in checks():
        yield request(ok, item)


def request(ok, item):
    claim, proof = item["claim"], item["proof"]
    if "txId" in claim:
        fields = [
            "checkTx",
            item["root"],
            proof["stakeRoot"],
            claim["index"],
            claim["txId"],
            *proof["nodes"],
        ]
    else:
        fields = [
            "checkPool",
            item["root"],
            proof["txRoot"],
            claim["total"],
            claim["index"],
            claim["poolId"],
            claim["amount"],
            proof["opening"],
        ]
    return [*context(item), *fields], [str(ok)]


def zero_checks(corpus):
    def opening(root, claim, path):
        return dict(
            root=root,
            context=corpus["context"],
            claim=claim,
            proof=dict(txRoot=corpus["txRoot"], opening=path),
        )

    for tree in corpus["stakes"]:
        for i, (pool, path) in enumerate(zip(sorted(tree["pools"]), tree["paths"], strict=True)):
            claim = dict(index=i, poolId=pool, amount=tree["pools"][pool], total=tree["total"])
            yield True, opening(tree["parent"], claim, path)
    for case in corpus["invalid"]:
        yield False, opening(case["root"], case["claim"], case["opening"])


def zero_haskell_cases():
    corpus = load("zero-stake/candidate")
    for tree in corpus["stakes"]:
        yield from pool_commands(tree)
        yield [*context(corpus), "parent", corpus["txRoot"], tree["root"]], [tree["parent"]]
    for ok, item in zero_checks(corpus):
        yield request(ok, item)


class V1(unittest.TestCase):
    def test_zero_stake_requires_the_candidate_rule(self):
        corpus = load("zero-stake/candidate")
        self.assertEqual(corpus, zero_stake_vectors())
        for i, (ok, item) in enumerate(zero_checks(corpus)):
            with self.subTest(i=i):
                with self.assertRaises(ValueError):
                    verify(**item)
                if ok:
                    verify(**item, allow_zero_stake=True)
                else:
                    with self.assertRaises(ValueError):
                        verify(**item, allow_zero_stake=True)

    def test_corpus_is_current(self):
        with tempfile.TemporaryDirectory() as tmp:
            generate(Path(tmp))
            expected = {p.name: p.read_bytes() for p in Path(tmp).iterdir()}
            self.assertEqual(expected, {p.name: p.read_bytes() for p in VECTORS.glob("*.json")})

    def test_all_openings(self):
        for i, (ok, item) in enumerate(checks()):
            with self.subTest(i=i):
                if ok:
                    verify(**item)
                else:
                    with self.assertRaises(ValueError):
                        verify(**item)

    def test_bounds_and_malleability(self):
        for key in [-1, True, 2**64, "0"]:
            with self.assertRaises(ValueError):
                index_key(key)
        with self.assertRaises(ValueError):
            json.loads('{"a":1,"a":2}', object_pairs_hook=unique)
        for ok, item in checks():
            if not ok:
                continue
            proof = item["proof"]
            if "nodes" in proof:
                proof["nodes"][-1] += "00"
            else:
                proof["opening"] = proof["opening"][:-2]
            with self.assertRaises(ValueError):
                verify(**item)


class HaskellConformance(unittest.TestCase):
    @unittest.skipUnless(
        os.environ.get("V1_HASKELL"), "set V1_HASKELL to the compiled Conformance adapter"
    )
    def test_haskell(self):
        self.compare(os.environ["V1_HASKELL"], haskell_cases(), 76)

    @unittest.skipUnless(
        os.environ.get("ZERO_STAKE_HASKELL"), "set ZERO_STAKE_HASKELL for the candidate library"
    )
    def test_zero_stake(self):
        self.compare(os.environ["ZERO_STAKE_HASKELL"], zero_haskell_cases(), 14)

    def compare(self, adapter, cases, count):
        commands, expected = zip(*cases)
        self.assertEqual(len(commands), count)
        payload = "".join(" ".join(map(str, row)) + "\n" for row in commands)
        result = subprocess.run(
            [adapter],
            input=payload,
            text=True,
            check=True,
            stdout=subprocess.PIPE,
        )
        for i, (line, fields) in enumerate(
            zip(result.stdout.splitlines(), expected, strict=True)
        ):
            with self.subTest(i=i):
                self.assertEqual(line.split(), fields)


if __name__ == "__main__":
    unittest.main()
