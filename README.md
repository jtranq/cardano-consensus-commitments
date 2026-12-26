# Cardano Consensus Commitments

[![Python review](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/review.yml/badge.svg?branch=main)](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/review.yml)
[![Haskell conformance](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/conformance.yml/badge.svg?branch=main)](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/conformance.yml)

## Abstract

A light client should be able to verify that a transaction appeared in a Cardano block or that a pool had a particular share of active stake in that epoch. We propose adding one Merkle root to each signed block header. Given an independently authenticated, settled header, a client could verify either claim with a compact proof. **Mainnet readiness remains unproven.** The prototype reproduced the expected roots during replay but missed several [performance targets](results/benchmarks.md#acceptance-criteria).

**Reproducibility and cost.** You can [check the published results](#current-evidence) and [verify the example proofs](review/reproduction.md#verify-the-example-proofs) on a personal computer without renting infrastructure. At rates similar to those we paid on Vast.ai, we estimate **US$15–25** for compute, storage and bandwidth to rerun the [benchmark suite](results/benchmarks.md#experiment-index). No GPU acceleration or specialized hardware is required.

**[Experimental review v0.1.0](https://github.com/jtranq/cardano-consensus-commitments/tree/review-v0.1.0)** · [Start reviewing](#start-reviewing) · [Path to Active](results/benchmarks.md#path-to-active)

[Problem](#problem-statement) · [Design](#proposed-commitment) · [Specification v1](specification/v1.md) · [Implementation](review/implementation.md) · [Evidence](#current-evidence) · [Readiness](results/benchmarks.md#acceptance-criteria) · [Example](review/reproduction.md#verify-the-example-proofs) · [Open questions](#open-questions) · [Research history](results/benchmarks.md#research-history)

## Problem statement

A partner chain that weights validators by Cardano stake needs to know which pool weights were active at an epoch boundary. A transaction showing that someone delegated to a pool cannot establish its share of active stake. [Authenticated Access to Consensus State, draft CPS #1377](https://github.com/cardano-foundation/CIPs/pull/1377) describes this gap.

## Proposed commitment

The prototype combines two roots in one 32-byte BLAKE2b-256 digest. Its CBOR encoding adds **34 bytes per header**. The existing block body hash stays in place. This field exists only on the private test network. Introducing it on mainnet would require a hard fork.

```text
        network magic + slot + epoch
                     │
              commitment_root
             ┌───────┴────────┐
       transactions      active_stake
       ordered Tx IDs    pool IDs and weights
```

A producer computes the root before signing. Full nodes recompute it from the block and ledger state and reject a missing or incorrect root. Validation requires no additional persistent database.

A transaction proof binds an ID to its position in the block. It says nothing about script success or whether an output remains unspent. A stake proof binds a pool to its weight in the active distribution Cardano uses for leader election. A delegation made today may take effect later. Pool weights alone cannot authenticate subsequent headers.

The proposal excludes general ledger state. In an early experiment, maintaining the UTxO index accounted for [98% of the time spent computing commitments](results/storage/summary.json). We recommend evaluating [ledger state commitments](https://cips.cardano.org/cip/CIP-0165) separately.

## Start reviewing

From the repository root, run this with Bash and Python 3.11 or later. No package installation or node build is needed.

```sh
python3 scripts/check_review.py
```

A successful run confirms the build pins, local links, artifact checksums, recorded recovery outcomes and generated figures. [Verify two compact proofs](review/reproduction.md#verify-the-example-proofs) with the same prerequisites or [choose a deeper check](#current-evidence).

## Current evidence

The trials used different prototypes. Each pair compares a run with commitments enabled against a run with them disabled.

| Workload | Result |
| --- | --- |
| [30 consecutive mainnet epochs](results/benchmarks.md#encoder-replay-results) | Haskell and Python agreed on the roots for all 638,103 blocks. Both used the same ledger-supplied pool weights. |
| [Offline replay](results/readiness/encoder-replay/summary.json) | Across seven complete pairs, replay time rose 0.19% at the median. The median increase in 99th percentile (p99) validation time was 0.266 ms. The eighth pair was interrupted. |
| [Peak memory](results/readiness/encoder-replay/bounds.json) | Three of seven pairs exceeded the 2% limit. The largest increase was 4.94%. |
| [Private networks](results/benchmarks.md#limits-of-the-review-evidence) | Nodes rejected invalid roots and recovered after forks and restarts. Some trials exceeded the 1% synchronization or 1 ms validation p99 limits. |

The [acceptance criteria](results/benchmarks.md#acceptance-criteria) call for one implementation to meet all four limits on a multi-node testnet with mainnet-scale UTxOs, transaction loads and script execution. Offline replay cannot measure live synchronization or forging.

## Open questions

- [CIP-0178](https://cips.cardano.org/cip/CIP-0178) proposes a dedicated transaction root. Should the two commitments share a header field or activate independently? Which [transaction encoding](specification/v1.md#relationship-to-cip-0178) should both proposals use?
- Can an eligible ledger have zero active stake? If so, how should the commitment encode it?
- Which era would introduce the new field and how should older clients handle the transition?
