# Cardano Consensus Commitments

## Abstract

A light client wants to verify how much active stake a pool had in a given epoch. A proof server can build a valid Merkle proof for any distribution it chooses unless the client already knows which root to trust. This research proposes that Cardano block producers put one commitment to ordered transaction IDs and active pool stake in the signed header. Full nodes would independently recompute it. Clients with an authenticated, sufficiently settled header could then verify either claim with a compact proof. The latest offline replay matched 638,103 reference commitments across 30 mainnet epochs. Median replay time rose 0.19%. Peak memory missed the 2% target in three of seven pairs. Private networks also recorded synchronization and validation overruns. **Experimental. Mainnet readiness remains unproven.**

The proposed limits are less than **1%** extra synchronization time, **1 ms** extra p99 latency for each of forging and validation, and **2%** extra peak resident memory. Validation should require **no additional persistent database**.

## Mainnet readiness checklist

Checked items record what the tested prototypes demonstrated. The remaining checks must use the same candidate implementation for transaction and stake commitments.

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

For each workload and hardware class, the [one-sided 95% upper confidence bound](results/benchmarks.md#analysis-and-reporting) must fall below the proposed limit. The [live pilot](results/benchmarks.md#results-by-receiver) did not establish those bounds. Offline replay excludes network synchronization and forging.

- [ ] Keep additional synchronization time below **1%**.
- [ ] Keep additional p99 block forging latency below **1 ms**.
- [ ] Keep additional p99 block validation latency below **1 ms**.
- [ ] Keep additional peak resident memory below **2%**.

## Problem statement

[Authenticated Access to Consensus State, draft CPS #1377](https://github.com/cardano-foundation/CIPs/pull/1377) describes why verifying a pool weight is a separate problem from proving a transaction was included or an output remains unspent. A bridge verifying a payment and a protocol selecting validators by Cardano stake need different facts.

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

**Evaluate UTxO commitments separately.** Updating that index accounted for [98% of commitment work in a 13,535-block experiment](results/benchmarks.md#utxo-index-updates). The current proposal excludes ledger state.

## Mainnet replay and proof costs

| Experiment | Finding |
| --- | --- |
| [Three commitments, 1,024 blocks](results/summary.json) | UTxO updates took 4.78 of the 4.87 seconds spent on commitments. |
| [Four UTxO indexes](results/updates/summary.json) | All roots matched. Packed updates were 27% faster in isolation. Disk storage cut initial heap use from 756 to 52 MB. |
| [Incremental compaction](results/storage/summary.json) | The slowest update fell from 7.19 s to 292 ms, but p99 rose from 12.52 to 22.64 ms. |
| [Transactions and stake, 51,770 blocks](results/pair/summary.json) | Both roots took 2.55 s alongside 326.47 s of ledger work. Median proofs were 456 bytes per transaction and 441 per pool. |
| [30 epochs on a Mac](results/readiness/summary.json) | Haskell and Python matched all 638,103 roots. Replay took 77.86% longer under heavy swapping. |
| [Computing only the root](results/readiness/root-cost.csv) | On decoded inputs, skipping proof construction cut runtime from 6.52 to 4.66 s and allocation from 20.11 to 10.77 GB. |
| [Epochs 640 to 669 on Linux](results/readiness/linux/summary.json) | Optimized replay took 0.20% and 0.45% longer. Validation p99 rose about 0.16 ms in both runs. |
| [Fixed-width encoder, 30 epochs](results/benchmarks.md#encoder-replay-results) | Median replay time rose 0.19% and validation p99 rose 0.266 ms. Peak memory rose by up to 4.94%. Epoch 667 exceeded the validation limit in three pairs. |
| [Garbage collection in epoch 667](results/benchmarks.md#garbage-collection-in-epoch-667) | All three p99 overruns persisted after excluding blocks that recorded a major collection. Excluding the next 250 blocks too reduced those differences to 0.11–0.41 ms. The original misses still count. |
| [Two controls in epoch 667](results/benchmarks.md#partial-results-for-epoch-667) | One of six planned rounds completed. Validation p99 rose 0.16 ms against the control average and 0.22 ms after excluding concurrent collection. Peak memory varied by 2.41% between identical controls. |

## Signed headers and recovery

| Experiment | Finding |
| --- | --- |
| [Invalid headers](results/devnet/scenarios.json) | Validators rejected both a missing root and a signed but incorrect root. |
| [Forks with different stake](results/readiness/network/divergence.json) | Nodes recovered the winning tip and stake root after rollbacks of 63, 54 and 66 blocks and subsequent restarts. |
| [One producer and two relays](results/readiness/network/network.json) | All 2,052 commitments matched. One relay’s validation p99 rose 1.08 ms. |
| [Seven nodes in three countries](results/readiness/wan/summary.json) | All 1,533 commitments matched. Cold sync took 3.48% and 3.91% longer. |
| [Preparing stake in advance](results/readiness/isolation/summary.json) | The root was ready at all six epoch transitions. Forging p99 rose at most 0.151 ms. |
| [Linux without swap or extra tracing](results/readiness/linux-plain/summary.json) | Validation p99 still rose by up to 4.72 ms and peak memory by up to 6.66%. |
| [Compact stake cache](results/readiness/compact/comparison.json) | Median peak memory overhead fell from 2.52% to 1.35%. All 72 fresh peers recovered the expected tip and stake root. |
| [Fixed block schedule](results/readiness/validation/summary.json) | With the compact cache, validation p99 rose 0.74 ms at the median. Two of ten pairs exceeded 1 ms. |

## Longer synchronization and fork trials

| Experiment | Finding |
| --- | --- |
| [8,194 blocks on simulated links](results/readiness/long-sync/summary.json) | Median sync time rose 1.63% and 0.62%. Averaging repeated controls reversed which link met the target. |
| [Separate Linux cores](results/readiness/linux-sync/summary.json) | Median increases were 0.05% and 0.76%. Four of twelve pairs exceeded 1%. |
| [Same chains across three hosts](results/readiness/wan-long-sync/summary.json) | Traffic rose 0.70%. Median sync time changed by −0.03% in the UK and +5.76% in Japan. One peer needed a retry. |
| [Live three-host network](results/readiness/wan-long/summary.json) | Forging met the limit in the only complete pair. UK relay validation p99 rose 21.30 ms and observer memory rose up to 7.96%. The second control ended on competing tips. |
| [Six-node fork analysis](results/readiness/fork-latency/summary.json) | Switches occurred in 8.8% of slow validations and 9.1% overall. The UK delay remains unexplained. |
| [36 Linux replays with fixed arrivals](results/readiness/fork-replay/summary.json) | All 4,680 switches were correct. With fewer timing markers, validation thread allocation rose 3.27%. Two of six pairs exceeded the 1 ms p99 limit. |
| [Fixed-width encoding](results/readiness/encoding/summary.json) | Allocation per stake root fell 64%. Extra allocation on the validation thread fell from 3.27% to 1.81%. All 50 replays recorded host swap activity. |
| [Linux encoder without swap](results/readiness/encoding-linux/summary.json) | Peak memory rose at most 1.22%. Extra p99 validation time was 0.153 ms at the median and 1.266 ms at worst. Total fork replay time rose 2.23%. |
| [Header reuse](results/benchmarks.md#reusing-the-signed-header) | All 2,312 blocks reconstructed byte for byte. Reusing headers could reduce traffic overhead from 0.70% to 0.38% in the model. Live timing is untested. |
| [Repeated controls](results/benchmarks.md#synchronization-variability) | Identical controls differed by at least 1% in 19 of 36 comparisons. Choosing the other control changed the verdict in ten. |
| [Block arrival and validation](results/benchmarks.md#results-by-receiver) | UK median sync changed by −0.38%. Validation p99 rose by up to 3.17 ms and peak RSS by 2.99%. Japan completed two of six rounds. Waiting for requested blocks accounted for 10.06 s of a 10.37 s slowdown in one round. |

Private trials used synthetic payments and omitted mainnet script execution and the full UTxO set. Independent checks used ledger-supplied pool weights. Light clients still need to authenticate headers.

[Check an epoch transition without running a node](results/benchmarks.md#check-two-headers-without-running-a-node) or see the [benchmark appendix](results/benchmarks.md#experiment-index) for the formats, measurements and reproduction commands.
