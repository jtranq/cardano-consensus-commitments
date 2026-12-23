# Updating the UTxO commitment

A block that spends one output changes one leaf bucket. The [first implementation](BENCHMARKS.md) unpacked every record in that bucket into a map and then packed them all again. An average bucket in this snapshot holds about 41 records. The [new implementation](https://github.com/jtranq/cardano-ledger/tree/a375d8923e56546cf3e84c4f1dc19b35272509fd/experimental/commitments) binary searches the sorted records for each edit and copies the untouched spans. It also keeps the branch digests in compact byte strings while hashing.

**Use packed updates when memory is available.** They reduced isolated update time by 27% and cumulative allocations by 50%. **Investigate buffered disk storage for smaller machines.** It needs much less heap and produced exactly the same commitments. The scratch file still grows without bound.

## Isolated update cost

The [release adapter](https://github.com/jtranq/ouroboros-consensus/tree/136c1d6a1373d41c01db97896c536a61914b2cee) captured the ledger's net changes for 13,535 mainnet blocks. Starting from 10,741,092 outputs at slot `205977556`, each implementation applied the first 12,511 blocks. We then timed 1,024 blocks spanning the transition to epoch 675. The measured window contained 13,268 additions and 17,719 deletions.

Each row below is the median of five passes from the same immutable starting root. The total includes the final flush. The per-block percentiles measure updates alone. The heap column measures live Haskell data after loading the starting snapshot and collecting garbage, before reading the trace. MB uses decimal units.

| Standalone index | Time for 1,024 blocks | p50 per block | p95 per block | Initial heap | Allocated per pass | File growth per pass |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Original map updates | 405.7 ms | 229 µs | 1,447 µs | 756 MB | 1,012 MB | 0 |
| Packed updates in memory | 295.8 ms | 166 µs | 926 µs | 762 MB | 510 MB | 0 |
| Packed updates on disk | 577.2 ms | 308 µs | 1,795 µs | 52 MB | 634 MB | 46.4 MB |
| Buffered writes to disk | 454.5 ms | 225 µs | 1,422 µs | 52 MB | 635 MB | 24.8 MB |

Allocations are cumulative. The standalone process peaked at 2.32 GB for the original index, 2.37 GB for the packed index and 334 MB for each disk variant. The OS can use additional memory to cache disk pages. These figures exclude the node's ledger and validation work.

## Replay with the ledger

We ran the packed in-memory version through `db-analyser` with full ledger validation. Every transaction, stake, UTxO and combined root matched the audit. The final index contained 10,734,520 outputs. The [new trace](results/updates/combined.roots.csv.gz) records wall-clock time inside each component, including extracting and encoding the ledger changes. The [ledger timer](results/updates/combined.csv.gz) stops before the commitment code.

| Metric | Original | Packed |
| --- | ---: | ---: |
| UTxO time over 1,024 blocks | 4.78 s | 3.56 s |
| Median UTxO time per block | 1.86 ms | 1.52 ms |
| p95 UTxO time per block | 18.21 ms | 13.81 ms |
| All commitment work in the window | 4.87 s | 3.63 s |
| Ledger timer | 21.02 s | 20.56 s |
| Initial index build | 37.03 s | 40.53 s |
| Whole process | 151.86 s | 151.16 s |
| Peak macOS footprint | 16.41 GB | 15.77 GB |

The measured UTxO time fell by 26%. The whole process spent most of its time loading and advancing the checkpoint and building the index. These were separate single runs under memory pressure with swapping and other processes active. The small difference in total runtime is inconclusive. Neither run measured network synchronization.

## Why buffering helps

The disk versions keep branch hashes and file offsets in memory. Each bucket read is checked against its cached digest. Appending a new version preserves the old one for rollback. Direct mode writes every changed bucket after each block.

There were 16,058 bucket updates but only 10,308 distinct buckets. Buffered mode computed every intermediate root and held the new bucket contents in memory. At the end of the window it compared the old and new trees by hash. It skipped unchanged subtrees, including buckets that returned to their initial contents. Keeping both the starting and unflushed ending versions live used 88 MB of heap in an extra untimed pass. Flushing took 39 to 67 ms. Deferring writes saved 47% of file growth. A synchronous flush can delay the next block.

Both disk modes wrote a 709 MB initial file. Advancing to the measurement window using direct writes grew it to 1.23 GB. The buffered run batches only the measured window. File growth counts appended bytes, excluding filesystem overhead. Flush drains the application buffer. It does not guarantee persistence through a crash.

These are temporary files. A production design would need to reclaim obsolete versions while keeping any buckets still needed for rollback. It would also need a way to restore or rebuild the offsets after restart. The first follow-up should bound pending bytes, measure incremental reclamation and test recovery and fork switches on a longer replay.

## Correctness and scope

All 20,480 per-block UTxO roots matched the original [audited trace](results/audit.roots.csv.gz). That audit compared the final root with a fresh scan of the ledger tables. The [format](FORMAT.md), proof sizes and authentication assumptions are unchanged. The tests cover conflicting edits in one bucket, rollback, proofs before and after flushing, cancelled writes and corrupted bucket data. The disk variants run in the standalone benchmark only. Cardano nodes and headers are unchanged.

The [raw timings](results/updates/timings-ns.csv.gz) give nanoseconds per slot and pass. The [report](results/updates/summary.json) includes each pass, allocation counts, file sizes and memory measurements. See the [reproduction steps](REPRODUCE.md#compare-utxo-indexes).

This was one short window on a 16 GB Apple M5 running macOS 26.4. The same trace and checkpoint were reused. The first buffered pass took 689 ms including the flush. Subsequent passes took 445 to 471 ms. The OS cache was left enabled. A cold start on slower storage could cost more. This experiment cannot establish an annual storage budget or an end-to-end sync penalty.
