# Cardano Consensus Commitments

[![Python review](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/review.yml/badge.svg?branch=main)](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/review.yml)
[![Haskell conformance](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/conformance.yml/badge.svg?branch=main)](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/conformance.yml)
[![Candidate lifecycle](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/candidate.yml/badge.svg?branch=main)](https://github.com/jtranq/cardano-consensus-commitments/actions/workflows/candidate.yml)

## Abstract

This is the experimental full-node reference implementation of [Native Transaction and Leader Election State Commitments for Cardano](https://github.com/jtranq/CIPs/tree/cip-consensus-commitments/CIP-consensus-commitments). Before signing or accepting a block, a node commits to its transaction IDs and the current and next epochs’ pool distributions. A verifier can then check an issuer’s stake and registered VRF key against a settled header from the preceding epoch.

The [30-epoch replay](review/replay-evidence.md) validated 638,103 mainnet blocks from a converted epoch 639 checkpoint. All 60 active and forecast distributions matched an independent calculation from ledger credentials. [Stock 11.1.0](review/replay-evidence.md#independent-control-from-the-unmodified-checkpoint) validated the same history from the unchanged checkpoint and matched all six deterministic observations on every block. Historical mainnet headers contain no v2 digest. The [private rehearsal](review/activation.md) tests signed commitments across a hard fork. The [standalone verifier](review/praos.md#standalone-replay) demonstrates one application of those commitments.

## Problem statement

A partner chain can use a pool’s active stake to select validators. A delegation transaction alone cannot establish the pool’s total weight or when it became active. [Authenticated Access to Consensus State, draft CPS #1377](https://github.com/cardano-foundation/CIPs/pull/1377) describes the gap.

## Proposed commitment

[Version 2](specification/v2.md) adds one 32-byte BLAKE2b-256 digest alongside the existing block body hash. The encoded header grows by **34 bytes**. Full nodes derive the root from the block and ledger state before signing or accepting it. Validation requires no additional persistent database. Mainnet activation would require a hard fork.

```text
              network magic + slot + epoch E
                            │
                     commitment_root
                 ┌──────────┴──────────┐
          transaction IDs         pool distributions
           in block order        ┌─────┴──────┐
                               epoch E     epoch E+1
                             pool ID, stake, VRF key hash
```

A settled, independently authenticated header in epoch E lets a client check an issuer’s keys and weight before verifying its first header in E+1. It still needs authenticated Praos nonce and certificate state, applicable rules, signature and leader checks, and chain selection. [Trust assumptions](specification/v2.md#verification) explain the limits.

A transaction proof establishes inclusion at a given position. It says nothing about script success or unspent outputs. We recommend evaluating [ledger state commitments](https://cips.cardano.org/cip/CIP-0165) separately. The UTxO index accounted for [98% of commitment computation time](results/storage/summary.json) in an early experiment.

## Start reviewing

The [Ledger and Consensus review patches](review/upstream.md) apply directly to the pinned IntersectMBO source trees. They reproduce the private v2 candidate and preserve the disabled mainnet rule. Use `python3 -S upstream/verify.py` with GitHub CLI to check both directions without compiling Haskell.

The [private activation rehearsal](review/activation.md) follows a live chain from Babbage through Conway into Dijkstra. It checks the header format at the first block of each era, snapshot recovery and compatibility with the stock node. These are forced private transitions. The [public testnet runbook](review/public-rehearsal.md) describes the remaining operator and maintainer decisions. No public activation era has been selected.

The [cache safety argument](review/cache.md) gives a machine-checked induction for the branch cache under explicit ledger assumptions. It covers both sides of the activation boundary and explains why a cache from the losing fork cannot be reused by epoch number alone.

Run this check from the repository root. It needs only Bash and Python 3.11+.

```sh
python3 scripts/check_review.py
```

This checks source revisions, checksums, links, recovery records and figures. [Verify a v2 proof](review/reproduction.md#verify-v2) without building a node. We estimate **US$20–30** to [rerun the v1 benchmark suite](review/reproduction.md#rerun-the-experiments) at comparable rental rates.

[V2 specification](specification/v2.md) · [Implementation](review/implementation.md) · [Reproduction guide](review/reproduction.md) · [Benchmark report](results/benchmarks.md)

## Release qualification

**Experimental.** The [canonical field change](review/qualification.md#canonical-commitment-field) restricts the digest to the exact 34-byte encoding required by the CIP. The [combined private run](review/combined.md) followed 374 blocks through two era changes and rolled back 59 blocks in a separate full-size trial. Both signed rejection trials passed. The original job failed to download their archive. A [fresh runner](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53232407980/job/164848310852) verified the five original archive digests and reproduced the reports.

The [v2 qualification report](review/qualification.md) tracks the evidence for each criterion. An independent implementation matched 62,223 historical pool openings across 11 ledger states. All eight [adjacent snapshot comparisons](review/qualification.md#historical-promotions) confirmed promotion, including two real VRF key rotations. The [30-epoch block scan](review/qualification.md#historical-transaction-and-commitment-scan) matched 638,103 transaction roots and checked 5,570,192 proofs. The historical v2 digests are hypothetical. The [pinned Haskell comparison](review/qualification.md#native-election-comparison) matched both Python implementations on 31 sampled bodies with original and reconstructed pool maps. It detected a premature key replacement in the epoch 655 forecast. Both Python verifiers agreed on 175,672 pool openings and 423 transaction paths at those digests. [Applying replacement keys early](review/qualification.md#a-wrong-root-can-pass-every-issuer-check) changed four distributions while passing every issuer check.

The [independent ledger reader](review/qualification.md#independent-ledger-inputs) rebuilt both epoch 674 distributions from 2,582,991 credential rows. Two implementations matched 5,616 pool openings and rejected 39,312 mutations using the next block's transaction root. The replay analyser exports both snapshots to check every pool, including the [56,853 entries with no blocks](review/qualification.md#full-validation-replay) in the reconstructed epoch maps. A [365-block private replay](review/qualification.md#private-credential-replay) reproduced the ledger inputs byte for byte after restore. The [reapplication test](review/qualification.md#rejection-on-reapplication) checks both signed negative controls against the initial and restored ledger.

The [full ledger replay](review/replay-evidence.md) used the same node and analyser as the combined private trial. It covered 56,853 active pool entries with no blocks. A [separate native restore](review/mainnet-window.md) matched the unmodified release on all 55,547 blocks across three boundaries. A [fresh runner](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53256120945/job/164924293881) reproduced both reports from the published archives and fresh block data. The [epoch 639 conversion](review/predecessor.md) is specific to the pinned fixture. Its starting state still needs independent authentication.

In the [extended private trial](review/qualification.md#four-epochs-with-a-relay-outage), three v2 nodes agreed on 233 blocks across four epochs with 2,317 transactions and 579 Plutus V2 spends. A relay missed an epoch boundary and caught up after restart. The same build recovered from an 84-block rollback in a separate fork test and reproduced a 100 ADA forecast change from a restored ledger.

With [10,734,520 initial outputs](review/qualification.md#two-nodes-at-full-utxo-count), the earlier v2 producer and a restarting relay agreed on 1,033 signed blocks across four private epochs. They processed 8,919 transactions including 2,230 Plutus V2 spends. In a [separate partition](review/qualification.md#partition-under-script-traffic), the same build rolled back 63 blocks, recovered both winning distributions and matched the winning chain through height 1,032. Independent checks matched 23,000 pool openings and rejected 161,000 mutations in each trial. The validator also [rejected a missing commitment and a false forecast](review/qualification.md#signed-rejection-during-script-traffic). Each rejection trial needed one retry after a slow mempool submission.

The [longest signed workload](review/snapshot-pressure.md#signed-restart-under-continuing-demand) used the same candidate as the 30-epoch replay. A producer and restarting relay with 10,734,520 initial outputs agreed on 8,201 signed blocks across 11 private epochs. They processed 101,369 transactions and 32,925 Plutus V2 spends. The producer included 939 script spends during the confirmed outage and 19,136 after the relay socket reopened. Two slow submissions needed a retry.

The [earlier signed run](review/sustained.md#full-size-producer-and-relay) covered 4,105 blocks across 13 epochs. Both signed runs cleared their backlogs. The [reduced pilot](review/sustained.md#a-cutoff-can-conceal-unfinished-work) still had 11,690 transactions outstanding at its original cutoff. One [stock trial](review/snapshot-pressure.md#same-4096-demand-rows) missed the post-restart observation window. The [timing records](review/snapshot-pressure.md#when-retries-appeared-on-chain) identify an overlap between snapshot writes and retry inclusion that needs a controlled study.

In the [signed fault trials](review/burst.md#signed-full-size-trials), each producer processed 34,545 transfers and 15,217 script spends. The validator rejected a missing commitment at height 681 and a false forecast at height 633 on separate networks. A competing producer discarded 77 blocks across two epoch boundaries and recovered the winning distributions. The nodes agreed on all 1,033 measured blocks of that branch.

Production qualification remains open. The [release study](review/qualification.md#run-on-an-admitted-replay-host) requires preparation from genesis on an admitted host. The [multi-node trials](review/combined.md#what-happened) still need representative contracts, independent operators and a [public activation rehearsal](review/public-rehearsal.md). The [production performance bounds](review/statistics.md) require paired measurements on each hardware class.

**Performance concerns remain.** In a [four-run calibration](review/node-clocks.md#four-live-networks), the diagnostic v2 build had 3.330 ms higher forging p99 and 1.733 ms higher relay validation p99 than diagnostic upstream. Peak RSS for the uninstrumented v2 producer was 7.33% higher than upstream. The runs shared one host with 150,000 initial outputs. Different leader schedules and block packing prevent attributing those differences to the commitment alone. Three long delays shifted with the reward timing window in a [stock control](review/node-clocks.md#moving-the-reward-threshold). No confidence limit has been established.

In a [native forecast experiment](review/forecast-cost.md#first-native-result), five implementations agreed on all 19,200 timed pool roots. A streaming fold lowered median time by 7.0% overall but was slower in first position on a map. A packed leaf encoder cut median allocation by 40.0%. The [formal proof](review/forecast-cost.md#equivalence-for-every-list-length) covers the tree traversal for every list length. On a second machine the ordinary fold was faster on every map under [four controls](review/forecast-cost.md#control-results). An [optional Consensus patch](review/upstream.md#optional-streaming-fold) uses that fold with the existing encoder. [Mixed producer and relay trials](review/upstream.md#results-with-both-implementations-on-one-network) passed across private activation, snapshot recovery and 2,066 blocks under script load. An [offline audit](review/upstream.md#offline-mixed-node-traffic-audit) reproduces both traffic runs from retained records. Boundary intervals were shorter with the patch, while overall snapshot-to-forge p99 was slightly higher. The patch remains separate from the candidate. The [fixed replay procedure](review/fixed-replay.md) removes differences in block packing from the validation comparison.

## Current evidence

In the [v2 trial](results/benchmarks.md#forecasting-the-next-issuer) a relay restored a snapshot before the forecast stake became active. Validators rejected a missing field and a signed false forecast. Across 964 mainnet issuers, the [historical comparison](results/benchmarks.md#historical-issuer-check) found no mismatched keys. Forecast proofs used 313–473 bytes excluding the claim and header.

[Version 1](specification/v1.md) is frozen at [`v1-frozen` (`4fcfcb6`)](https://github.com/jtranq/cardano-consensus-commitments/tree/4fcfcb69af146360c1b6c598138d836640c0a5ec). It covers transactions and current stake. **All timings below are from v1 builds.** V2 must compute the forecast by the first block of each epoch.

| V1 workload | Finding |
| --- | --- |
| [30 mainnet epochs](results/benchmarks.md#swap-free-mainnet-replay-results) | Six passes matched 638,103 roots each. Median offline replay time rose 0.50%. Peak memory rose [up to 8.43%](results/benchmarks.md#investigating-the-memory-misses). An [interrupted follow-up](results/benchmarks.md#interrupted-export-comparison) also missed the memory target. |
| [Cold synchronization](results/benchmarks.md#integrated-cold-synchronization) | Median time rose 0.115% and peak memory rose 1.21%. Individual rounds missed both targets. |
| [Three-host Plutus trial](results/benchmarks.md#three-host-results) | Forging p99 rose 0.250 ms. Validation p99 rose 0.350 ms in Latvia and [12.446 ms in India](results/benchmarks.md#india-relay-latency). |
| [Frozen node recovery](results/benchmarks.md#frozen-node-recovery) | Snapshot recovery and a 69-block rollback succeeded with 250,000 initial UTxOs. |

The [CIP acceptance criteria](https://github.com/jtranq/CIPs/blob/c94cc2cb3f04ece726448f1cd6c7baefdd6e8dcc/CIP-consensus-commitments/README.md#acceptance-criteria) apply to one candidate. For each workload and hardware class, the one-sided 95% upper confidence bound on the median paired increase over upstream must stay below 1% for synchronization time, 2% for peak resident memory and 1 ms each for forging and validation p99.

## Continuous header verification

The [Praos checkpoint analysis](review/praos.md) separates state a client can advance from signed headers from ledger inputs it must authenticate separately. A v2 header by itself cannot initialize the nonce and certificate state. The [reference client](scripts/praos.py) checks 129 private successors, including two epoch transitions, with no change to the 34-byte extension. The second transition assumes ledger-valid forecasts. By default the client stops before using a distribution outside the checkpoint. A separate [mainnet diagnostic](review/praos.md#scope-of-the-two-archives) verifies VRF and KES on 21,444 original headers. The [recovered epoch 639 state](review/praos.md#recovering-the-historical-starting-state) supplies all starting counters and independently yields the published epoch 640 and 641 nonces. Mainnet stake proofs remain synthetic.

[Three replay passes](review/praos.md#measurements) measured a median 0.713 ms per mainnet header with all 21,444 counter checks. The full v2 stream at that production rate is projected at 66.8 bytes/s before transport overhead. [Signed fork tests](review/praos.md#rejection-and-fork-tests) show why the header predicate cannot select a settled chain.

## Open questions

The [relationship to CIP-0178](specification/v1.md#relationship-to-cip-0178), activation era and authentication of the remaining Praos inputs need review. V2 still needs a full replay and production-scale network trials.
