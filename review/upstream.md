# Reviewing the upstream changes

The [Ledger patch](../upstream/ledger.patch) and [Consensus patch](../upstream/consensus.patch) reconstruct the private v2 sources from two pinned IntersectMBO revisions. The [manifest](../upstream/manifest.json) records the base commits, complete Git trees and SHA-256 digests of both patches. The node itself is unchanged at `206291115de9cc2c6661827e60748468062f421b`. No patch activates commitments on mainnet or an existing public network.

| Project | Upstream commit | Changed files | Resulting Git tree |
| --- | --- | ---: | --- |
| [Cardano Ledger](https://github.com/IntersectMBO/cardano-ledger/tree/526942ec923cff341ade0560740e5f2834e582ee) | `526942ec` | 8 | `b301b61895dc07cf6d11155f483c7e0052805d82` |
| [Ouroboros Consensus](https://github.com/IntersectMBO/ouroboros-consensus/tree/88ae3dbc203891130b77247d9efd0f5606da1533) | `88ae3dbc` | 18 | `313c8dabcc5ae2029cf53bfc0228563ffed8c048` |

## Verify without a compiler

Use Bash, Git, GitHub CLI and Python 3.12 or newer. Run from the reference repository. The export directory must be new.

```sh
python3 -S upstream/verify.py --export "$EXPORT"
```

The [checker](../upstream/verify.py) fetches the pinned archives with GitHub CLI and reconstructs their complete Git trees in temporary directories. It verifies the base trees before applying either patch. For each patch, it checks the resulting tree, number of changed files and reverse application. It checks the Consensus module against [the exact v2 source](../devnet/v2/Commitment.hs). It also reverses the [codec change](../devnet/v2/ledger.patch) to the complete reference Ledger tree and reapplies it. Omit `--export` for a disposable check. The optional export contains patched source in `ledger` and `consensus`.

For an existing [v2 build](qualification.md#candidate-identity), start from the opposite side of the comparison. No download is needed.

```sh
python3 -S upstream/verify.py --build "$BUILD"
```

This mode reads the pinned reference commits by object ID, applies the codec change and module substitution used by the build in a temporary Git index, reverses each patch to the upstream tree, then reapplies and reverses it. It leaves the checkout and its real index unchanged. It checks committed sources. A modified worktree or a substituted executable needs separate provenance checks. The [full-size trial records](qualification.md#full-size-trials-on-one-build) bind the measured executable and Cabal plan.

Both upstream archives matched the complete Git trees on 1 January 2027. The Ledger result matched the pinned reference checkout after the [canonical field change](qualification.md#canonical-commitment-field). The Consensus result matched the pinned fork after substituting the one module. Comparing the recursive upstream and reference trees found exactly the 26 paths in the patches. No comparison of the default branches or newer releases is implied.

## Review boundaries

* **Ledger** owns the Praos header codec, KES signing input, transaction trie and the private support library. Check ten-field backward compatibility, definite eleven-field records, size accounting and malformed fields. The library also carries earlier experimental helpers. Removing unused exports or moving the package into a maintained component would produce a new candidate.
* **Consensus** selects the ledger view, checks presence and equality on application and reapplication, and owns forging, branch-local caches, snapshot restore and translation. Review the network and era predicate before any deployment. Private magic 20261228 is a test convention. The CIP requires agreement on the production activation era and the parent-derived rules. A header's claimed version cannot select its own validity rule.
* **Operations** should retain the pinned CLI, Cabal plans, build flags, protocol configuration, chain identity and trial records. The patches exclude the replay observer, incompatible producers and performance instrumentation. They are review inputs for the pinned revisions. No upstream submission, public activation or endorsement is implied.

The [qualification report](qualification.md) tracks outstanding testing. Any rebase, activation change or modification to the deployed code requires a fresh comparison and a qualification set tied to that release candidate.

## Optional streaming fold

The [follow-up patch](../upstream/forecast.patch) changes a single Consensus module on top of the original review patches. It keeps the existing cache, wire format, validation rule and private activation predicate. [Native measurements and a proof of tree equivalence](forecast-cost.md) motivate this trial. The optional build has its own identity. The original release evidence cannot qualify it.

The [checker](../upstream/verify.py) verifies the [extra tree and module digests](../upstream/forecast.json) and reverses this additional patch **before** exporting the original candidate. For independent inspection, use a fresh export as above and apply the follow-up explicitly.

```sh
git -C "$EXPORT/consensus" apply --check "$PWD/upstream/forecast.patch"
git -C "$EXPORT/consensus" apply "$PWD/upstream/forecast.patch"
```

For an executable trial, start with the full [combined candidate build](combined.md) using `V2_LATE_CONTROLS=true` and `--negative`. The [builder](../readiness/forecast/stream.sh) links `stream` and `stream-check`, checks plan equality and restores both upstream trees. The [mixed trial](../readiness/forecast_trial.py) runs a historical comparison, two private activations with the producer and relay swapped, three signed controls against the patched validator and two private traffic runs. Each traffic run uses 150,000 outputs and 2,875 pool registrations. The candidate workflow includes this trial with the `forecast_cost` input.

```sh
bash readiness/forecast/stream.sh "$V2"
python3 readiness/forecast_trial.py new-interop --run "$V2" "$CLI" "$STOCK_NODE"
python3 readiness/forecast_trial.py new-interop
```

### Results with both implementations on one network

The [mixed trial](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53312686344/job/165103205447) on 2 January 2027 linked a separate producer `97b85cde…` and a new lifecycle checker after applying the optional patch. The original `63f72fd8…` producer stayed intact. Both nodes used Cabal plan `d8703891…`. The patched checker reproduced 31 historical election pairs, including eight changes under premature VRF substitutions, and rejected a premature replacement presented as the correct epoch 655 forecast.

| Producer → relay | Babbage | Conway | Dijkstra, first epoch | Dijkstra, next epoch | Legacy prefix | Restored slot |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Original → streaming | 128 | 114 | 111 | 9 | 128 | 1 |
| Streaming → original | 124 | 126 | 106 | 8 | 124 | 1 |

Each relay reopened its Babbage snapshot after Conway began, caught up and matched every producer block through Dijkstra. The unmodified 11.2.4 peer selected exactly the Babbage prefix. The two payments in each run exercised the Conway ledger and a Dijkstra spend of its output. Both relays matched the final changed stake. The patched validator rejected an early field at slot 12 with zero accepted blocks. It rejected a missing field and a false forecast at slot 240 after exactly 130 and 112 accepted blocks, respectively.

The two additional private traffic runs each began with 150,000 outputs and 2,875 pools. Each producer and relay agreed byte for byte on 1,033 blocks across four epochs with 8,919 transactions including 2,230 Plutus V2 spends. Both runs rejected the deliberate script failure. Across the eight first blocks the auditors accepted 46,000 pool openings and rejected 322,000 altered cases. These are repeated checks of two views across eight boundaries. The runs shared initial funds and transaction order. Their leader slots and block packing differed, giving first promoted stake changes of 27,800 and 30,900 ada respectively.

The [receipt](../results/qualification/forecast/interop/evidence.json) links the [summary](../results/qualification/forecast/interop/summary.json) and [signed activation chains](../results/qualification/forecast/interop/activation.cbor.zst) to the archived job. The runner downloaded the original ZIP by ID, verified the SHA-256 digest and repeated both reports. Direct artifact download from the development environment returned HTTP 403. The retained files were recovered against both matching job log receipts. Recompute the activation and rejection checks and cross-check the load summary with `python3 readiness/forecast_trial.py`. While the 14-day archive exists, `python3 readiness/forecast_archive.py --restore new-records` also verifies the original load chains with GitHub CLI.

This is evidence of compatibility between **two implementations of the pool traversal** sharing the rest of the node. The single-pool activation networks do not exercise multi-leaf pairing. The historical comparison and separate traffic runs cover that case. These private, single-host runs give no release confidence bounds. The streaming node needs its own full replay, competing branches, full-scale stress, independent operator deployments and performance qualification before adoption.

### Offline mixed-node traffic audit

A [fresh runner](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53318274342/job/165120777751) verified the original 10,414,971-byte ZIP, its two Gzip workload members, the activation records and the complete reports. It recompressed the public CBOR without changing its contents. The [load receipt](../results/qualification/forecast/interop/load-receipt.json) binds the original evidence record to the compressed and uncompressed digests of both runs. The retained [original producer](../results/qualification/forecast/interop/honest.cbor.zst) and [streaming producer](../results/qualification/forecast/interop/stream.cbor.zst) records contain both peers' blocks, genesis inputs, snapshots, transaction batches, public timing events and role identities. The original ZIP and Gzip container bytes are subject to archive expiry.

With repository dependencies installed, run `python3 readiness/forecast_archive.py` offline. This rechecks the transition and fault records, regenerates the public funds and genesis inputs, compares producer and relay histories and recomputes the load reports from every block. It checks the digest of each raw CBOR record against the second runner. Reproducing the original Gzip and ZIP digest checks requires the original archive. Offline checks cannot re-establish which executables ran on the host.

| Producer → relay | First blocks of epochs 1, 2, 3 in ms | Snapshot to forge p99, ms | Leader to forge p99, ms | Relay validation p99, ms | Producer / relay peak RSS, KiB |
| --- | --- | ---: | ---: | ---: | ---: |
| Original → streaming | 2.612, 2.216, 2.119 | 0.530 | 12.305 | 30.955 | 444,268 / 424,396 |
| Streaming → original | 1.986, 2.007, 2.018 | 0.542 | 12.959 | 31.222 | 426,976 / 401,844 |

These are [machine log intervals](node-clocks.md) from the uninstrumented nodes. The first column of timings uses the mempool snapshot to forged block interval. Those three blocks in each run were the only snapshot-to-forge intervals above 1 ms. The three slowest leader-to-forge intervals in both runs followed the reward threshold. The original node put 5, 5 and 1 transactions in the boundary blocks. The patched node put 1, 2 and 1 there. Only 525 nonempty blocks had identical transaction groups at the same position in the ordered demand, covering 5,226 transactions. On that subset snapshot-to-forge p99 was 0.534 ms with the original producer and 0.770 ms with the patched producer.

Shorter boundary intervals here coexist with higher overall p99 on the streaming producer. The reciprocal relay roles, different leader schedules, ledger work and one host prevent attributing either effect to the patch. Neither run had upstream without v2 as its control. Keep the original candidate while measuring both binaries on identical input states, including the first access after a boundary or a restore.
