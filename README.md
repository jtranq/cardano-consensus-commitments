# Cardano Consensus Commitments

[![Python review](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/review.yml/badge.svg?branch=main)](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/review.yml)
[![Haskell conformance](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/conformance.yml/badge.svg?branch=main)](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/conformance.yml)

## Abstract

We propose one Merkle root in each signed Cardano block header. Given an independently authenticated, settled header, a light client could verify transaction inclusion or a pool’s active stake with a compact proof. Added forging latency stayed below 1 ms at the 99th percentile (p99) in six private trials after preparing stake at startup. Cutting extra relay allocation by 37% still left validation above target in some trials. **Mainnet readiness remains unproven.**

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

A **stake proof** shows a pool’s weight in the distribution Cardano uses for leader election that epoch. A new delegation may take effect later. Pool weights alone cannot authenticate subsequent headers.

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

Network trials used simulated links on one VM. Replay used one validator.

| Workload | Result |
| --- | --- |
| [Cold synchronization](results/benchmarks.md#integrated-cold-synchronization) | Across six rounds the median increase was 0.115% for sync time and 1.21% for peak memory. One round missed the 1% sync target. Three missed the 2% memory target. |
| [Original producer](results/benchmarks.md#integrated-live-production) | Forging p99 rose by a median of 1.063 ms. Three of six rounds missed the 1 ms target. |
| [Revised producer](results/benchmarks.md#live-results-after-preparing-stake) | Forging p99 rose by a median of 0.064 ms and at most 0.403 ms. The near relay missed the validation target twice. The far relay missed three times. |
| [Matched relay replay](results/benchmarks.md#matched-relay-results) | Median added validation p99 was 0.071 ms. Increases reached at least 1 ms in 30 of 96 pairs and 26 of 96 identical upstream repeats. |
| [Revised relay](results/benchmarks.md#allocation-results) | Extra allocation fell from 52.3 to 32.8 kB per block. Validation p99 still rose ≥1 ms in 28/96 local pairs. |
| [30 consecutive mainnet epochs](results/benchmarks.md#encoder-replay-results) | Haskell and Python agreed on the roots for all 638,103 blocks. Both used the same ledger-supplied pool weights. |
| [Offline replay](results/readiness/encoder-replay/summary.json) | Seven pairs had median increases of 0.19% in time and 0.266 ms in validation p99. [Peak memory](results/readiness/encoder-replay/bounds.json) missed in three. Pair eight was interrupted. |
| [Recovery](results/benchmarks.md#recovery-after-preparing-stake) | The revised node rejected both invalid headers, restored a previous snapshot and recovered the correct stake after three small forks. |

Only one planned pair finished in the [earlier three-host trial](results/benchmarks.md#limits-of-the-review-evidence). The [acceptance criteria](results/benchmarks.md#acceptance-criteria) require one implementation to meet every target under realistic network conditions with mainnet-scale UTxOs and script workloads.

## Open questions

- [CIP-0178](https://cips.cardano.org/cip/CIP-0178) proposes a dedicated transaction root. Should the two commitments share a header field or activate independently? Which [transaction encoding](specification/v1.md#relationship-to-cip-0178) should both proposals use?
- Can an eligible ledger have zero active stake? If so, how should the commitment encode it?
- Which era would introduce the new field and how should older clients handle the transition?
