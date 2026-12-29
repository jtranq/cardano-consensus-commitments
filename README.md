# Cardano Consensus Commitments

[![Python review](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/review.yml/badge.svg?branch=main)](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/review.yml)
[![Haskell conformance](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/conformance.yml/badge.svg?branch=main)](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/conformance.yml)

## Abstract

We propose one Merkle root in each signed Cardano block header. Given an independently authenticated, settled header, a light client could verify transaction inclusion or a pool’s active stake with a compact proof. Across 30 mainnet epochs, median offline replay time rose 0.50% against upstream. Peak memory and private relay validation missed their targets. Even identical upstream relays sometimes differed by over 1 ms at the 99th percentile (p99). **Mainnet readiness remains unproven.**

## Problem statement

A partner chain that selects validators by Cardano stake needs each pool’s active weight. Finding a delegation transaction proves neither the pool’s total stake nor when that delegation became active. [Authenticated Access to Consensus State, draft CPS #1377](https://github.com/cardano-foundation/CIPs/pull/1377) describes this gap.

## Proposed commitment

Our private test network adds a 32-byte BLAKE2b-256 digest to the signed header alongside the existing block body hash. The new field adds **34 bytes per header** after CBOR encoding. Introducing it on mainnet would require a hard fork.

```text
        network magic + slot + epoch
                     │
              commitment_root
             ┌───────┴────────┐
       transactions      active_stake
       ordered Tx IDs    pool IDs and weights
```

A producer computes the root before signing. Full nodes recompute it from the block and ledger state and reject a missing or incorrect root. Validation requires no additional persistent database.

A **transaction proof** shows where an ID appears in the block. Script success and unspent outputs require separate evidence.

A **stake proof** shows a pool’s weight in the distribution Cardano uses for leader election that epoch. Delegations can take effect later. Pool weights alone cannot authenticate subsequent headers.

The proposal excludes general ledger state. In an early experiment, maintaining the UTxO index accounted for [98% of the time spent computing commitments](results/storage/summary.json). We recommend evaluating [ledger state commitments](https://cips.cardano.org/cip/CIP-0165) separately.

## Start reviewing

Run this from the repository root with Bash and Python 3.11+ (standard library only).

```sh
python3 scripts/check_review.py
```

This checks revisions, checksums, links, recovery records and figures. You can also [verify two proofs](review/reproduction.md#verify-the-example-proofs) locally.

We estimate **US$15–25** to [rerun the benchmark suite](review/reproduction.md#rerun-the-experiments) at comparable Vast.ai rates, including compute, storage and bandwidth.

[Specification v1](specification/v1.md) · [Implementation](review/implementation.md) · [Reproduction guide](review/reproduction.md) · [Full benchmark report](results/benchmarks.md)

## Current evidence

The network trials below used simulated links on one VM. Replay used one validator.

| Workload | Result |
| --- | --- |
| [Cold synchronization](results/benchmarks.md#integrated-cold-synchronization) | Median sync time rose 0.115% and peak memory rose 1.21%. One of six rounds missed the 1% sync target. Three missed the 2% memory target. |
| [Original producer](results/benchmarks.md#integrated-live-production) | Forging p99 rose 1.063 ms at the median. Three of six rounds missed 1 ms. |
| [Revised producer](results/benchmarks.md#live-results-after-preparing-stake) | Forging p99 rose by a median of 0.064 ms and at most 0.403 ms. Both relays missed the validation target in some rounds. |
| [Revised relay](results/benchmarks.md#relay-allocation-results) | Extra validation allocation fell 37% in a local comparison. |
| [Swap-free Linux relay](results/benchmarks.md#swap-free-relay-results) | Median validation p99 rose 0.235 ms across layouts. Misses occurred in 42/96 pairs and 38/96 identical controls. |
| [10,000-block controls](results/benchmarks.md#repeatability-results) | Identical upstream runs differed by ≥1 ms in 0/8 pairs, then 2/8 on repetition. Peak memory differed by at most 0.895% in the repeat. |
| [30 consecutive mainnet epochs](results/benchmarks.md#swap-free-mainnet-replay-results) | Six enabled passes matched all 638,103 reference roots. Both implementations used ledger-supplied pool weights. |
| [Offline replay](results/readiness/qualification/replay/summary.json) | Validation p99 rose at most 0.933 ms against upstream and 1.704 ms against the disabled adapter. Peak memory rose up to 8.43% against upstream. |
| [Recovery](results/benchmarks.md#recovery-after-preparing-stake) | The revised node rejected both invalid headers, restored a previous snapshot and recovered the correct stake after three small forks. |

Only one planned pair finished in the [earlier three-host trial](results/benchmarks.md#limits-of-the-review-evidence). The [acceptance criteria](results/benchmarks.md#acceptance-criteria) require one implementation to meet every target under realistic network conditions with mainnet-scale UTxOs and script workloads.

## Open questions

- [CIP-0178](https://cips.cardano.org/cip/CIP-0178) proposes a dedicated transaction root. Should the two commitments share a header field or activate independently? Which [transaction encoding](specification/v1.md#relationship-to-cip-0178) should both proposals use?
- Can an eligible ledger have zero active stake? If so, how should the commitment encode it?
- Which era would introduce the new field and how should older clients handle the transition?
