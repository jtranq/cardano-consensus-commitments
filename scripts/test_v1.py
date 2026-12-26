"""Exercise the review corpus in Python and optionally in the pinned Haskell library."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from review_vectors import generate, VECTORS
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


def haskell_cases():
    txs = {t["name"]: t for t in load("transactions")}
    pools = {s["name"]: s for s in load("stakes")}
    for t in txs.values():
        for path in t["paths"] or [dict(index=0, nodes=[])]:
            yield ["tx", path["index"], *t["ids"]], [t["root"], *path["nodes"]]
    for s in pools.values():
        rows = [v for k in sorted(s["pools"]) for v in (k, s["pools"][k])]
        for i, path in enumerate(s["paths"]):
            yield ["pool", i, s["total"], *rows], [s["root"], path]

    def context(item):
        return [item["context"][k] for k in ("network", "slot", "epoch")]

    for item in load("contexts"):
        tx = txs[item["transactions"]]["root"]
        pool = pools[item["stake"]]["root"]
        yield [*context(item), "parent", tx, pool], [item["root"]]
    for ok, item in checks():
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
        yield [*context(item), *fields], [str(ok)]


class V1(unittest.TestCase):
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
        commands, expected = zip(*haskell_cases())
        self.assertEqual(len(commands), 76)
        payload = "".join(" ".join(map(str, row)) + "\n" for row in commands)
        result = subprocess.run(
            [os.environ["V1_HASKELL"]],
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
