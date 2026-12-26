# Cardano Consensus Commitments

[![Python review](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/review.yml/badge.svg?branch=main)](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/review.yml)
[![Haskell conformance](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/conformance.yml/badge.svg?branch=main)](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/conformance.yml)

## Abstract

A light client checking a pool's active stake needs to know which Merkle root to trust. We propose that Cardano producers sign one root covering ordered transaction IDs and active pool stake in each block header. Full nodes would recompute the root. A client with an independently authenticated, settled header could verify either claim with a compact proof. Across 30 mainnet epochs the prototype matched 638,103 reference roots. Median offline replay time rose 0.19%. Peak memory missed the 2% limit in three of seven pairs. Private networks also recorded synchronization and validation overruns. **Mainnet readiness remains unproven.**

**Reproducibility and cost.** You can [check the published results](#current-evidence) and [verify the example proofs](#verify-an-example) on a personal computer without renting infrastructure. At rates similar to those we paid on Vast.ai, we estimate **US$15–25** for compute, storage and bandwidth to rerun the [benchmark suite](results/benchmarks.md#experiment-index). No GPU acceleration or specialized hardware is required.

**[Experimental review v0.1.0](https://github.com/jtranq/cardano-consensus-commitments/tree/review-v0.1.0)** · [Start reviewing](#start-reviewing) · [Path to Active](#path-to-active)

[Problem](#problem-statement) · [Design](#proposed-commitment) · [Specification v1](specification/v1.md) · [Implementation](#implementation) · [Evidence](#current-evidence) · [Readiness](#mainnet-readiness-checklist) · [Example](#verify-an-example) · [Open questions](#open-questions) · [Research history](results/benchmarks.md#research-history)

## Problem statement

[Authenticated Access to Consensus State, draft CPS #1377](https://github.com/cardano-foundation/CIPs/pull/1377) describes why verifying a pool weight is a separate problem from proving a transaction was included or an output remains unspent. A transaction ID alone cannot tell a partner chain how to weight its validators.

[CIP-0178](https://cips.cardano.org/cip/CIP-0178) proposes a dedicated transaction trie root in the header. This prototype puts a transaction trie and the active stake tree under a shared parent. Its node encodings are experimental. Agreement on the transaction bytes and header layout is still open. [CIP-0165](https://cips.cardano.org/cip/CIP-0165) concerns ledger state serialization and commitments.

## Proposed commitment

The private prototype appends one 32-byte BLAKE2b-256 digest to the signed header body. Its CBOR encoding adds 34 bytes. The existing block body hash stays in place. Current mainnet headers do not contain this field.

```text
        network magic + slot + epoch
                     │
              commitment_root
             ┌───────┴────────┐
       transactions      active_stake
       ordered Tx IDs    pool IDs and weights
```

| Scope | What a verifier can establish |
| --- | --- |
| Transaction | An ID occurs at a particular block position. Script success and unspent status require other evidence. |
| Active stake | A pool has a particular weight in the Praos distribution used for that block's epoch. A current delegation balance can differ. |
| Header trust | The client supplies its network, protocol context and an independently authenticated, settled header. Pool weights alone cannot authenticate subsequent Praos headers. |
| Proof serving | Servers need the transaction IDs or epoch distribution and the other subtree root. Historical queries require retained inputs, paths or replay. |

**Evaluate UTxO commitments separately.** Updating that index accounted for [98% of timed commitment work](results/storage/summary.json) in a 13,535-block experiment (32.42 of 33.07 seconds before the final flush). The current proposal excludes ledger state.

## Start reviewing

From the repository root, run this with Bash and Python 3.11 or later. No package installation or node build is needed.

```sh
python3 scripts/check_review.py
```

A successful run confirms the build pins, local links, artifact checksums, recorded recovery outcomes and generated figures. [Verify two compact proofs](#verify-an-example) with the same prerequisites or [choose a deeper check](#current-evidence).

To reproduce the original snapshot, first run `git switch --detach review-v0.1.0` in a clean clone. Use `main` for the current instructions and CI checks.

## Mainnet readiness checklist

**5 of 11 demonstrated across prototypes.** The remaining checks must use one candidate implementation. The performance targets below apply separately to each workload and hardware class.

### Correctness, recovery and storage

- [x] Match transaction, stake and combined roots in [independent Haskell and Python implementations](results/benchmarks.md#encoder-replay-results) across 638,103 mainnet blocks. Both used ledger-supplied pool weights.
- [x] [Reject missing commitments and signed but incorrect commitments](results/readiness/validation/scenarios.json) before adopting a block.
- [x] [Recover the winning tip and active stake root](results/readiness/validation/divergence.json) after competing forks, rollbacks across epoch boundaries and node restarts in private trials.
- [x] Validate commitments [without an additional persistent database](results/benchmarks.md#synchronization-and-storage). Each signed header grows by 34 bytes.

### Production testing

- [x] Replay [30 consecutive mainnet epochs](results/benchmarks.md#encoder-replay-results) with full ledger validation using the latest encoder. Seven complete pairs covered epochs 640 through 669. The eighth pair was interrupted.
- [ ] Sustain a multi-node testnet under realistic network conditions with mainnet-scale UTxOs, transaction loads and script execution.
- [ ] Repeat invalid commitment and recovery tests under that load across epoch transitions, competing forks, rollbacks and restarts.

### Performance

Each [one-sided 95% upper confidence bound](results/benchmarks.md#analysis-and-reporting) must fall strictly below its limit. Offline replay excludes network synchronization and forging.

- [ ] Keep additional synchronization time below **1%**.
- [ ] Keep additional p99 block forging latency below **1 ms**.
- [ ] Keep additional p99 block validation latency below **1 ms**.
- [ ] Keep additional peak resident memory below **2%**.

## Current evidence

Choose the scope before running a check. **Only `--evidence vectors` compiles Haskell.**

| Operation | Prerequisites and scope |
| --- | --- |
| [Snapshot](#start-reviewing), `recovery` or `rejection` | Bash and Python 3.11+. Reads local records. |
| `--archives` or individual report checks | [Install the pinned Python packages](results/benchmarks.md#reproduce-the-replay) with `python3 -m pip install -r requirements.txt`. Reprocesses retained evidence. |
| `--evidence vectors` | [Native prerequisites](specification/v1.md#cross-language-check), GHC 9.6.7, Cabal 3.12.1.0 and Python with `cbor2`. Fetches and builds the pinned library. |
| [Fresh experiments](results/benchmarks.md#experiment-index) | Separate build environment, original inputs and hardware suited to the workload. |

For one record run `python3 scripts/check_review.py --evidence NAME` using the last column. For all retained reports run `python3 scripts/check_review.py --archives`. The [manifest](review/manifest.json) lists the exact revisions and commands.

| Claim and workload | Build profile | Finding and limitation | Check |
| --- | --- | --- | --- |
| Compact proofs | `conformance` | Demonstrated on [v1 vectors](specification/v1.md#cross-language-check). Both languages agreed on 76 requests. | `vectors` |
| Roots across 30 mainnet epochs | `cloud-encoder` | [Seven complete pairs](results/benchmarks.md#encoder-replay-results) matched. Median validation p99 rose 0.266 ms. Replay excludes sync and forging. | `replay` |
| Peak memory in that replay | `cloud-encoder` | Threshold missed in three pairs. [Maximum increase](results/readiness/encoder-replay/bounds.json) was 4.94%. Pair eight was interrupted. | `memory` |
| Epoch 667 collector overlap | `gc-trace` | [Incomplete](results/benchmarks.md#partial-results-for-epoch-667). One round showed +0.16 ms against controls that differed by 0.23 ms. | `collector` |
| Rejection and fork recovery | `compact` | [Demonstrated](results/benchmarks.md#cold-synchronization-and-recovery) on small private fixtures. The invalid producer used `precompute`. | `recovery` |
| Scheduled production | `validate-compact` | [Forging p99](results/benchmarks.md#validation-and-forging) rose at most 0.131 ms. Validation missed the limit twice in ten pairs. | `scheduled` |
| Live three-host production | `validate-compact` | [One complete pair](results/benchmarks.md#live-results). UK relay validation p99 rose 21.30 ms. The next control diverged. | `live` |
| Cold sync over two routes | `encoding-new` | [Threshold missed](results/benchmarks.md#results-by-receiver) in three of six UK pairs. Japan completed two of six. | `receivers` |

Production performance on one implementation with realistic script execution and mainnet-scale UTxOs remains **unmeasured**. No result above establishes the required confidence bounds.

![Changes in synchronization time, forging and validation p99, and peak memory across individual pairs](results/figures/performance.svg)

The panels use different workloads and scales. Pair labels start at 1 in execution order. Negative values mean a lower measurement with commitments enabled. The [analysis plan](results/benchmarks.md#analysis-and-reporting) explains why the exploratory samples cannot support production confidence intervals.

![Build profiles and measured outcomes by workload, including missing production evidence](results/figures/coverage.svg)

[Regenerate both figures](scripts/review_figures.py) with `python3 scripts/review_figures.py`. The replay validation column uses p99 across the full window. [Three individual epoch comparisons](results/benchmarks.md#garbage-collection-in-epoch-667) missed the limit. The [fixed-arrival trial](results/benchmarks.md#linux-encoder-results) uses recorded blocks and omits live synchronization.

## Implementation

The [private node build](devnet/build.sh) combines a [stock node revision](https://github.com/IntersectMBO/cardano-node/commit/206291115de9cc2c6661827e60748468062f421b), a ledger checkout for the header codec, a separate ledger checkout for the commitment library and a consensus fork. The [offline analyser](scripts/build.sh) uses a different consensus release. Each range starts at the upstream baseline. Use the focused change to review the relevant code in isolation.

| Component | Baseline to research revision | Focused change | Check |
| --- | --- | --- | --- |
| Ledger header codec | [`526942e..4d36cc2`](https://github.com/jtranq/cardano-ledger/compare/526942ec923cff341ade0560740e5f2834e582ee...4d36cc26f1bd9542db73623119b2f80476ee0d35) | [`4d36cc2`](https://github.com/jtranq/cardano-ledger/commit/4d36cc26f1bd9542db73623119b2f80476ee0d35) | Header encoding and decoding |
| Commitment library | [`6392233..9c41433`](https://github.com/jtranq/cardano-ledger/compare/6392233cd10d35175775fa4839b7b1756c82d84d...9c414333f2e89983ae17d399ba921d9fc4216f9a) | [`ea75106`](https://github.com/jtranq/cardano-ledger/commit/ea75106906023027ca5a15cee87ac2d133967891) | [Root and proof vectors](specification/v1.md#cross-language-check) |
| Consensus 5.5 private rule | [`88ae3db..b534566`](https://github.com/jtranq/ouroboros-consensus/compare/88ae3dbc203891130b77247d9efd0f5606da1533...b534566f5cb636fba9852e0e12ad8f34114e3585) | [`b534566`](https://github.com/jtranq/ouroboros-consensus/commit/b534566f5cb636fba9852e0e12ad8f34114e3585) | [Signed blocks](results/benchmarks.md#what-changes-in-the-node) |
| Consensus 4.1 replay | [`c85b71d..720ed92`](https://github.com/jtranq/ouroboros-consensus/compare/c85b71d7e98c32fa95b4011a892ab910ffb4bb93...720ed9293cd3ebbc492c1de3488817c3ae55f910) | [`720ed92`](https://github.com/jtranq/ouroboros-consensus/commit/720ed9293cd3ebbc492c1de3488817c3ae55f910) | [Thirty epochs](results/benchmarks.md#encoder-replay-results) |

The [review manifest](review/manifest.json) pins each build, its inputs and its evidence checks. Profile names match the build scripts. For example, `compact` tested recovery while `validate-compact` added timing markers. The shared results directory contains records from both.

### Protocol changes

The [codec](https://github.com/jtranq/cardano-ledger/blob/4d36cc26f1bd9542db73623119b2f80476ee0d35/libs/cardano-protocol/src/Cardano/Protocol/Praos/BlockHeader.hs) reads both layouts and signs the extended header body. The [derivation](https://github.com/jtranq/ouroboros-consensus/blob/b534566f5cb636fba9852e0e12ad8f34114e3585/ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Ledger/Commitment.hs) selects the ordered IDs and ticked distribution. [Forging](https://github.com/jtranq/ouroboros-consensus/blob/b534566f5cb636fba9852e0e12ad8f34114e3585/ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Ledger/Forge.hs) inserts the digest. [Block application and reapplication](https://github.com/jtranq/ouroboros-consensus/blob/b534566f5cb636fba9852e0e12ad8f34114e3585/ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Ledger/Ledger.hs) enforce equality and restore branch-local state. An implementation must maintain those behaviors across era transitions, snapshot recovery and rollbacks. A hard fork would replace the private network gate.

### Optional optimizations

The [transaction encoder](https://github.com/jtranq/cardano-ledger/commit/a8b7fab0d7562ef4df1800e7222a1d5aa86bd1ee) avoids retaining proof paths. The [stake cache](https://github.com/jtranq/ouroboros-consensus/commit/190331c15fd401472fcbb68a40034fde99bc68dd) prepares the next root incrementally on each branch. [Compact storage](https://github.com/jtranq/cardano-ledger/commit/ae4749768069cc88c9f10798fd8e04d6c91cdc58) and [fixed-width encoding](https://github.com/jtranq/cardano-ledger/commit/83081d14e3631a340ffd3ec38cf5abdfe635134e) reduce allocations. These are implementation choices. A proof server may instead retain trees or regenerate paths from historical inputs.

### Research tooling

The [historical replay adapter](https://github.com/jtranq/ouroboros-consensus/commit/c062c2ee68624a6302ebd224c1a244177267d5c0), [validation timers](https://github.com/jtranq/ouroboros-consensus/commit/13d4c632864fe207f94de1d3dc4bac398cf03837), [reward tracing](https://github.com/jtranq/cardano-ledger/commit/1b9b2ad0b4ff6af299258bd370cfe0d0a25ba11d) and [collector markers](https://github.com/jtranq/ouroboros-consensus/commit/bd36227894aef623a5c8ff76690a540fc0081772) measure experiments. They are outside the proposed node changes. The [negative producer](devnet/build.sh) deliberately signs a root calculated with the wrong network magic. Use the named `honest` binary for normal private trials. The `incompatible` binary is only for rejection tests.

## Verify an example

With Python 3.11 or later, check a transaction and a pool weight across a private epoch boundary. The verifier uses only the standard library. These [signed headers](results/devnet/boundary.json) supply test anchors. A live client must authenticate the headers independently.

```sh
python3 scripts/verify_v1.py specification/vectors/transaction.json \
  --network 20261224 --slot 199 --epoch 1 --index 0 \
  --root b56de035714a62bcb653cfe82a870843fed8a41b86c2cc682896a588c22dd48b \
  --tx-id f3ca815cea518b5108849fdf5fce98feca4f213ddd37ee2a797d2a17258d05ad

python3 scripts/verify_v1.py specification/vectors/pool.json \
  --network 20261224 --slot 201 --epoch 2 --index 0 \
  --root 530556355b2dfb89fbf159433c3847a8c9245f672c96bb6bd8f5fbab5ae0693c \
  --pool-id 87b1d2eaf2faf7bf433478fddcad5dfa493f207cb938978c9d19ef68 \
  --amount 720004400000000 --total 720004400000000
```

Changing a slot or amount invalidates the proof. The [v1 vectors](specification/v1.md#conformance-vectors) include multi-pool paths. The older `scripts/verify.py` checks the three-child format.

[Check two private headers across an epoch boundary](results/benchmarks.md#check-two-headers-without-running-a-node) with Python. The example reconstructs both roots from complete inputs. Its fixed header hash is a test anchor. It cannot establish chain selection or settlement.

## Open questions

Identical controls differed by 2.41% in peak memory in the epoch 667 trial. The [interrupted and failed runs](results/benchmarks.md#limits-of-the-review-evidence) limit what we can conclude.

- Should Cardano adopt a shared parent or allow the transaction and stake commitments to activate independently?
- Can an eligible ledger have zero active stake? If so, which encoding should that state use?
- Which era would introduce the new header and how should legacy clients handle the transition?
- Can a single implementation meet all four performance limits with realistic scripts, UTxO state and network conditions?

## Path to Active

These are proposed criteria for a future CIP. First agree on the relationship to CIP-0178, the complete input domain, the era boundary and legacy decoding. Publish the agreed CDDL and vectors. Have independent teams reproduce the bytes and verify distribution selection from ledger state.

Then compare a single integrated build with an unmodified node and an instrumented control. Repeat the 30-epoch replay and exercise the full checklist on a representative multi-node testnet. Publish failed runs and confidence bounds. Review the codec, block size, API and operator implications with maintainers before proposing any activation.

[Research history and measurements](results/benchmarks.md#research-history) · [Reproduction instructions](results/benchmarks.md#experiment-index) · [CIP process](https://cips.cardano.org/cip/CIP-0001)
