"""Guard the controls, sampling schedule and archived measurements of the pilot."""

from collections import Counter
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import cbor2

from integrated import (
    ARMS,
    DATA,
    ORDER,
    PLACEMENT,
    SIGNED,
    check_genesis,
    match_plans,
    node_plan,
    read_cbor,
)
from integrated_report import (
    check_runs,
    compare,
    distribution,
    durations,
    live_inputs,
    h,
    signed_blocks,
    u64,
    verify_host,
    MAGIC,
)


class IntegratedTest(unittest.TestCase):
    def test_use_linked_plan_after_codec_and_lifecycle_tests(self):
        with TemporaryDirectory() as folder:
            build = Path(folder)
            cache = build / "dist-newstyle/cache/plan.json"
            cache.parent.mkdir(parents=True)
            cache.write_text('{"component": "original"}')
            self.assertEqual(node_plan(build)["component"], "original")
            (build / "honest.plan.json").write_text(cache.read_text())
            cache.write_text('{"component": "lifecycle"}')
            (build / "incompatible.plan.json").write_text('{"component": "fixture"}')
            self.assertEqual(node_plan(build)["component"], "original")

    def test_build_plans(self):
        def plan(*rows):
            return {
                "compiler-id": "ghc",
                "cabal-version": "3",
                "cabal-lib-version": "3",
                "os": "linux",
                "arch": "x86_64",
                "install-plan": rows,
            }

        node = {"pkg-name": "node", "pkg-version": "1", "flags": {"a": False}}
        lib = {
            "pkg-name": "cardano-commitment-poc",
            "pkg-version": "0.1.0.0",
            "component-name": "lib",
        }
        base = plan(node)
        match_plans(base, plan(lib, node))
        for other in (
            base,
            plan(lib, node | {"pkg-version": "2"}),
            plan(lib, node | {"flags": {"a": True}}),
            plan(lib, node) | {"compiler-id": "other"},
        ):
            with self.assertRaises(ValueError):
                match_plans(base, other)

    def test_host(self):
        host = dict(
            workload="live",
            placement=PLACEMENT["live"],
            allowed=list(range(9)),
            order=list(map(list, ORDER)),
        )
        binaries = dict(upstream="a", disabled="b", enabled="b")
        verify_host(host | dict(binaries=binaries), "live")
        for override in (dict(upstream="b"), dict(disabled="a")):
            with self.assertRaises(ValueError):
                verify_host(host | dict(binaries=binaries | override), "live")

    def test_balance_and_paging(self):
        for column in zip(*ORDER, strict=True):
            self.assertEqual(Counter(column), {k: 2 for k in ARMS})

        def counter(t):
            return dict(ticks=t, steal=0, swapKiB=0, pswpin=0, pswpout=0)

        rows = []
        for i, arms in enumerate(ORDER):
            for arm in arms:
                rows.append(
                    dict(
                        index=i,
                        arm=arm,
                        before=counter(len(rows)),
                        after=counter(len(rows) + 1),
                    )
                )
        check_runs(rows)
        for changed in (rows[:-1], rows + [rows[-1]], [rows[1], rows[0], *rows[2:]]):
            with self.assertRaises(ValueError):
                check_runs(changed)
        for override in (dict(swapKiB=1), dict(pswpin=1), dict(steal=3), dict(ticks=0)):
            with self.assertRaises(ValueError):
                check_runs([rows[0] | dict(after=counter(1) | override), *rows[1:]])

    def test_batched_candidates(self):
        self.assertEqual(durations([1, None, 4], [None, 3, 8]), [4])
        for end in ([0], [None, 3], [-1], [1.5]):
            with self.assertRaises(ValueError):
                durations([1], end)

    def test_strict_thresholds_and_pairing(self):
        def observation(i, arm, t, v, r):
            return i, arm, dict(syncUs=t, forgeP99Us=v, peakRss=r)

        effects = compare(
            [
                observation(0, "enabled", 101, 3000, 102),
                observation(0, "disabled", 102, 2000, 100),
                observation(0, "upstream", 100, 2000, 100),
                observation(1, "upstream", 2000, 3000, 300),
                observation(1, "disabled", 2000, 2800, 300),
                observation(1, "enabled", 1800, 2000, 300),
            ]
        )
        primary = effects["enabledVsUpstream"]
        self.assertEqual(primary["syncUs"]["median"], -4.5)
        self.assertEqual(primary["forgeP99Us"]["paired"], [1, -1])
        self.assertTrue(all(row["misses"] == 1 for row in primary.values()))
        self.assertEqual(
            effects["enabledVsDisabled"]["forgeP99Us"]["paired"], [1, -0.8]
        )

    def test_common_live_inputs_and_store_inventory(self):
        runs = [
            dict(
                arm=arm,
                chain=dict(stakeRoots={"0": "abc"}, txSequenceSha256="def"),
                resources=[dict(dbEntries="ledger immutable")],
            )
            for arm in ARMS
        ]
        self.assertEqual(live_inputs(runs)["addedEntries"], [])
        runs[-1]["resources"][0]["dbEntries"] += " other"
        self.assertEqual(live_inputs(runs)["addedEntries"], ["other"])
        for override in (
            dict(stakeRoots={"0": "changed"}),
            dict(txSequenceSha256="changed"),
        ):
            with self.assertRaises(ValueError):
                live_inputs(
                    [*runs[:-1], runs[-1] | dict(chain=runs[-1]["chain"] | override)]
                )

    def test_genesis(self):
        files = read_cbor(DATA / "integrated", "genesis")
        check_genesis(files)
        files["on"]["shelley-genesis.json"] += b" "
        with self.assertRaisesRegex(ValueError, "digest"):
            check_genesis(files)

    def test_signed_record(self):
        raw = read_cbor(SIGNED, "on")[0]
        body, sig = cbor2.loads(raw)
        pools = read_cbor(SIGNED, "weights")[0]
        total = sum(pools.values())
        root = distribution(
            dict(
                total=dict(stakeSet=total),
                pools={k.hex(): dict(stakeSet=v) for k, v in pools.items()},
            )
        )
        active = {0: pools}
        row = dict(
            tip=h(raw).hex(),
            measuredBlocks=1,
            activeStake={"0": total},
            stakeRoots={"0": root.hex()},
            headerSequenceSha256=sha256(h(raw)).hexdigest(),
            txSequenceSha256=sha256().hexdigest(),
            commitmentSequenceSha256=sha256(u64(0) + body[10]).hexdigest(),
        )
        samples = [
            dict(
                slot=0,
                epoch=0,
                height=0,
                txs=0,
                bodyBytes=body[6],
                headerBytes=len(raw),
            )
        ]
        signed_blocks(row, active, [raw], samples, [], MAGIC)
        with self.assertRaisesRegex(ValueError, "digest"):
            signed_blocks(row | dict(tip=""), active, [raw], samples, [], MAGIC)
        body[10] = bytes(32)
        with self.assertRaisesRegex(ValueError, "commitment"):
            signed_blocks(row, active, [cbor2.dumps([body, sig])], samples, [], MAGIC)
