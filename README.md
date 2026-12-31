# Cardano Consensus Commitments

[![Python review](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/review.yml/badge.svg?branch=main)](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/review.yml)
[![Haskell conformance](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/conformance.yml/badge.svg?branch=main)](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/conformance.yml)
[![Candidate lifecycle](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/candidate.yml/badge.svg?branch=main)](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/candidate.yml)

## Abstract

We propose one Merkle root per signed Cardano block header. With an independently authenticated, settled header, light clients could verify transaction inclusion or active pool stake using compact proofs. Across 30 mainnet epochs offline replay slowed 0.50% at the median. Peak memory [missed the 2% target](results/benchmarks.md#memory-diagnostic-results). An [incomplete follow-up](results/benchmarks.md#interrupted-export-comparison) recorded another miss without per-block exports. In a [three-host trial](results/benchmarks.md#three-host-results) with 10.7 million initial UTxOs, all nodes agreed on 1,026 blocks. Against upstream, 99th-percentile (p99) validation time rose 0.350 ms in Latvia and [12.446 ms in India](results/benchmarks.md#india-relay-latency). A [controlled replay](results/benchmarks.md#rollback-limit-results) stayed below the 1 ms target but could not explain the live miss. **Mainnet readiness remains unproven.**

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

We estimate **US$20–30** to [rerun the benchmark suite](review/reproduction.md#rerun-the-experiments) at comparable Vast.ai rates, including compute, storage and bandwidth.

[Specification v1](specification/v1.md) · [Implementation](review/implementation.md) · [Reproduction guide](review/reproduction.md) · [Full benchmark report](results/benchmarks.md)

## Current evidence

The [current candidate](review/implementation.md#frozen-private-candidate) passed [snapshot recovery and a 69-block rollback](results/benchmarks.md#frozen-node-recovery) with 250,000 initial UTxOs. The following results cover earlier builds. Only the three-host trial used intercontinental links.

| Workload | Result |
| --- | --- |
| [Cold synchronization](results/benchmarks.md#integrated-cold-synchronization) | Median time rose 0.115% and peak memory rose 1.21%. One round missed the 1% sync target. Three missed the 2% memory target. |
| [Revised producer](results/benchmarks.md#live-results-after-preparing-stake) | Forging p99 rose 0.064 ms at the median and at most 0.403 ms. |
| [Swap-free Linux relay](results/benchmarks.md#swap-free-relay-results) | Validation p99 rose 0.235 ms at the median. 42/96 pairs and 38/96 identical controls missed. |
| [Optimized relay, 10,000 blocks](results/benchmarks.md#optimized-relay-results) | Within one binary, p99 rose 0.312 ms at the median and at most 1.078 ms. Against upstream, 3/8 rounds exceeded 1 ms. Identical controls differed by up to 4.013 ms. |
| [30 consecutive mainnet epochs](results/benchmarks.md#swap-free-mainnet-replay-results) | Six enabled passes matched all 638,103 reference roots. Both implementations used ledger-supplied pool weights. |
| [Offline replay](results/readiness/qualification/replay/summary.json) | Validation p99 rose at most 0.933 ms against upstream and 1.704 ms against the disabled adapter. Peak memory rose [up to 8.43%](results/benchmarks.md#investigating-the-memory-misses). |
| [Three-host Plutus trial](results/benchmarks.md#three-host-results) | Both runs included 8,919 identical transactions with 2,230 script spends. Forging p99 rose 0.250 ms. Peak memory rose at most 0.394%. |
| [Full-size recovery tests](results/benchmarks.md#rejection-and-recovery-at-full-utxo-count) | The India relay recovered from a snapshot. Separately, the same build rejected both invalid headers and recovered the winning stake after a 57-block rollback and restart. |

The [acceptance criteria](results/benchmarks.md#acceptance-criteria) require sustained traffic and repeated measurements on one candidate. Most live UTxOs were dormant.

## Open questions

We recommend a shared parent if [CIP-0178](https://cips.cardano.org/cip/CIP-0178) activates at the same time. If its transaction field ships first, preserve it. The [trie encoding](specification/v1.md#relationship-to-cip-0178) and [activation era](specification/v1.md#version-selection-and-compatibility) still need agreement.
