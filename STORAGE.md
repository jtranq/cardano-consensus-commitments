# Recovering and compacting the UTxO index

A node that appends every updated bucket eventually spends most of its disk space on spent outputs and obsolete copies. Rewriting the whole live set at once delayed a single block by over seven seconds. Spreading the copy over 512 blocks reduced the longest measured commitment update to **292 ms**. The cost moved into those 512 blocks. The 95th percentile over the whole run nearly doubled.

Incremental compaction is the better starting point for further research. The current design still pauses block processing to publish checkpoints. The next experiment should move copying and publication off the block-processing thread and measure how far a bounded queue falls behind during a busy replay. The results here do not justify making the commitment mandatory.

## Latency and resource costs

The same 13,535 mainnet blocks were validated three times. Times below measure the incremental work of maintaining all three commitments and their combined root. Each long run with commitments published 18 checkpoints after the initial one.

| Measurement | Synchronous compaction | Incremental compaction |
| --- | ---: | ---: |
| Median commitment work per block | 0.915 ms | 0.967 ms |
| p95 | 5.52 ms | 10.30 ms |
| p99 | 12.52 ms | 22.64 ms |
| Longest block update | 7,191 ms | 292 ms |
| Median over the 512 blocks after the first trigger | 1.03 ms | 14.61 ms |
| p95 over those 512 blocks | 4.82 ms | 31.91 ms |
| Final checkpoint outside the last block | 7,427 ms | 86 ms |
| Commitment work including final flush | 39.53 s | 33.16 s |
| Active file at the end | 708 MB | 848 MB |
| Retained files at the end | 1,563 MB | 854 MB |
| Peak file space during the forward run | 1,583 MB | 1,599 MB |
| Index writes after initial build | 1,754 MB | 1,045 MB |

At slot `206107121` the synchronous checkpoint took 7.17 seconds. The incremental checkpoint took 265 ms. Copying over the following 512 blocks raised their total commitment time from 0.84 to 8.77 seconds. The incremental writer finished reconciling the new file at slot `206124726`. That checkpoint took 139 ms.

**The runs ended at different stages of compaction.** The synchronous writer completed a second copy at shutdown. The incremental writer crossed the threshold again at that same final checkpoint and had no further blocks to drive the second copy. The difference in bytes written and total commitment time therefore includes deferred work. It cannot establish a sustained write reduction. Decimal MB and GB are used for measurements.

| Whole analyser process | Disabled | Synchronous | Incremental |
| --- | ---: | ---: | ---: |
| Ledger timer | 78.64 s | 96.77 s | 100.58 s |
| Initial index build | N/A | 32.82 s | 34.34 s |
| Elapsed | 134.79 s | 247.69 s | 244.07 s |
| Peak macOS footprint | 10.09 GB | 15.08 GB | 15.39 GB |
| Peak resident memory | 4.54 GB | 3.03 GB | 4.32 GB |

Do not use the earlier 52 MB standalone heap figure to estimate additional node RAM. These process measurements include the entire in-memory ledger. Swapping can push resident memory down while total memory demand rises.

## Restart and rollback

Both fresh processes reproduced all 317 remaining blocks from the previous checkpoint, including the transaction, stake, UTxO and combined roots. The index took 6.86 seconds to recover in the synchronous run and 5.42 seconds in the incremental run. The whole processes took 100.13 and 81.48 seconds respectively. They had to reconstruct Cardano ledger state separately from an older snapshot.

The synchronous restart briefly needed **2.28 GB** of index files. The new file had to be written before either of two existing versions could be retired. The incremental restart peaked at 866 MB and ended before the next copy took place. Leave space for a third data file when planning a rollback.


## Workload and comparison

The analyser validated 13,535 mainnet blocks from slot `205977601` to `206246905` across the transition from epoch 674 to 675. These blocks made 322,776 net UTxO changes. The initial snapshot held 10,741,092 outputs. The final index held 10,734,520. All modes used the same in-memory ledger configuration. The control disabled commitments. Both other runs computed the transaction, active stake, UTxO and combined roots at every block.

The [earlier comparison](UTXO.md) measured the index on its own. In this experiment the analyser keeps the full ledger in memory. Timing includes validation, garbage collection and input encoding. The process timer also includes loading the snapshot, constructing the index, writing results and shutting down. The hook timer covers only the added work on each block. It includes any checkpoint made on that block. The last short interval is flushed at shutdown and included once in the reported total.

These are single runs on a 16 GB Apple M5 running macOS 26.4 with GHC 9.6.7. The machine swapped. Other local tasks ran concurrently, including some build work during the control and restart testing. A few seconds of difference between runs is inconclusive. Disk usage is the logical size of index files. Writes are application bytes for bucket data and manifests. Neither measures physical SSD writes, page cache or filesystem overhead.

## When a checkpoint becomes usable

The offline adapter writes a checkpoint after 1,024 blocks or 32 MiB of staged bucket data. A block is always finished first. Repeated edits count toward that threshold even when they later cancel. Each checkpoint has a 3,145,853-byte manifest containing the network, slot, block hash, UTxO root and bucket locations. The writer syncs the data before replacing the older of two manifests. The hash of a manifest detects corruption. It does not authenticate a chain point.

The synchronous version copies the live records into a new file when obsolete records exceed 128 MiB. The incremental version starts a copy at that threshold. Each subsequent block copies one range of 512 buckets out of 262,144. A later checkpoint reconciles changes since the copy started before switching files. The threshold triggers work. Both disk usage and pending data can exceed their thresholds. Prefix ranges contain different amounts of data.

Only files still needed for a published checkpoint or an ongoing copy are retained after a successful checkpoint. Up to three data files can coexist during a switch. A rollback beyond the two retained checkpoints needs a ledger rebuild. No historical proofs are archived by this experiment.

## Verification

An [independent Python implementation](scripts/check_roots.py) read the packed snapshot and recomputed UTxO commitments from the pinned ledger changes. This checks the index algorithm. It relies on the analyser for ledger transitions. The last 1,024 blocks were also compared against the [original audit](BENCHMARKS.md), which rebuilt the final index from the ledger tables.

A fresh analyser process selected the previous published checkpoint at slot `206240345`. It checked the network, slot and header hash against the ledger. It rehashed the live records and compared the result to the expected root from the first run. This simulates a known root. Cardano headers do not currently authenticate that value.

The tests include a child process that exits abruptly after writing uncommitted data. They also cover wrong fork and network identities, torn manifests, corrupt buckets, cancelled edits, switching to an older checkpoint and updates while a copy is underway. Power loss, disk exhaustion, deep chain reorganizations and live block production remain untested.

Both strategies matched all 13,535 independently recomputed UTxO roots and all four audited roots at each of the last 1,024 blocks. Every checkpoint agreed on the block hash and root. These are offline research commitments. They have no effect on Cardano validation or chain selection.

The [measurements](results/storage/summary.json), [raw traces](results/storage/) and [reproduction instructions](REPRODUCE.md#replay-with-compaction-and-recovery) cover the full comparison. The [ledger fork](https://github.com/jtranq/cardano-ledger/tree/3ef3f4cdfd0f52208d2363b839cd540194f9f859/experimental/commitments) implements the index. The [release adapter](https://github.com/jtranq/ouroboros-consensus/tree/0f2f84b03d215f72a69bce1e6c2a31d957f57e72) supports this snapshot. The [newer consensus adapter](https://github.com/jtranq/ouroboros-consensus/tree/fbb4c35b670bfd11a86c4cc9a528ee733af5c076) was build-checked only.
