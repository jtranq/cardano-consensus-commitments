# Cardano Consensus Commitments

[![Python review](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/review.yml/badge.svg?branch=main)](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/review.yml)
[![Haskell conformance](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/conformance.yml/badge.svg?branch=main)](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/conformance.yml)

## Abstract

A light client should be able to verify that a transaction appeared in a Cardano block or that a pool had a particular share of active stake in that epoch. We propose adding one Merkle root to each signed block header. Given an independently authenticated, settled header, a client could verify either claim with a compact proof. **Mainnet readiness remains unproven.** Median synchronization overhead was small. Forging latency exceeded the target in a live pilot. [Follow-up measurements](results/benchmarks.md#fixed-body-results) identified a startup cost when the producer first builds the active stake root.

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

Run this from the repository root with Bash and Python 3.11 or later. It uses only the standard library.

```sh
python3 scripts/check_review.py
```

This checks the source revisions, artifact checksums, local links, recorded recovery outcomes and generated figures. You can also [verify two proofs](review/reproduction.md#verify-the-example-proofs) locally without renting infrastructure.

We estimate **US$15–25** to [rerun the benchmark suite](review/reproduction.md#rerun-the-experiments) at comparable Vast.ai rates, including compute, storage and bandwidth.

[Specification v1](specification/v1.md) · [Implementation](review/implementation.md) · [Reproduction guide](review/reproduction.md) · [Full benchmark report](results/benchmarks.md)

## Current evidence

The pilot compared the integrated candidate with upstream on one Linux VM. Earlier studies used different prototypes.

| Workload | Result |
| --- | --- |
| [Cold synchronization](results/benchmarks.md#integrated-cold-synchronization) | Across six rounds the median increase was 0.115% for sync time and 1.21% for peak memory. One round missed the 1% sync target. Three missed the 2% memory target. |
| [Live production](results/benchmarks.md#integrated-live-production) | The 99th percentile (p99) for forging rose by a median of 1.063 ms. Three of six rounds missed the 1 ms target. Both relays also recorded validation misses. The links were simulated. |
| [30 consecutive mainnet epochs](results/benchmarks.md#encoder-replay-results) | Haskell and Python agreed on the roots for all 638,103 blocks. Both used the same ledger-supplied pool weights. |
| [Offline replay](results/readiness/encoder-replay/summary.json) | Across seven complete pairs, the median increase was 0.19% for replay time and 0.266 ms for validation p99. The eighth pair was interrupted. |
| [Peak memory](results/readiness/encoder-replay/bounds.json) | Three of seven pairs exceeded the 2% limit. The largest increase was 4.94%. |
| [Private networks](results/benchmarks.md#integrated-recovery) | The integrated node rejected missing and incorrect commitments. It recovered the winning stake root after three stake-changing forks and restarts. |

Only one planned pair finished in the [earlier three-host trial](results/benchmarks.md#limits-of-the-review-evidence). The [acceptance criteria](results/benchmarks.md#acceptance-criteria) require one implementation to meet every target under realistic network conditions with mainnet-scale UTxOs and script workloads.

## Open questions

- [CIP-0178](https://cips.cardano.org/cip/CIP-0178) proposes a dedicated transaction root. Should the two commitments share a header field or activate independently? Which [transaction encoding](specification/v1.md#relationship-to-cip-0178) should both proposals use?
- Can an eligible ledger have zero active stake? If so, how should the commitment encode it?
- Which era would introduce the new field and how should older clients handle the transition?
