# First mainnet replay

A light client could check the sample pool’s weight with a 473-byte path to a trusted root. The expensive part for the node was maintaining the UTxO tree. It accounted for 98.2% of the measured commitment time. The next experiment should compare a transaction and stake commitment with a more memory-efficient UTxO index before proposing that all nodes maintain the full tree.

## Block processing

The analyser validated 1,024 consecutive Conway blocks, 512 on each side of the transition from epoch 674 to 675. They contained 4,887 transactions and 30,987 net UTxO changes. The first block was at slot `206226644`. The last was at `206246905`.

| Combined run | Median per block | p95 | At the epoch boundary | Total |
| --- | ---: | ---: | ---: | ---: |
| Transaction IDs | 0.012 ms | 0.035 ms | 0.035 ms | 0.015 s |
| Active stake and epoch lookup | 0.032 ms | 0.077 ms | 24.182 ms | 0.061 s |
| UTxO changes | 1.862 ms | 18.211 ms | 49.407 ms | 4.782 s |
| Top root and cache update | 0.009 ms | 0.018 ms | 0.092 ms | 0.010 s |
| All commitment work | 1.919 ms | 18.298 ms | 73.716 ms | 4.868 s |

The combined run spent 21.02 seconds in the existing ledger timer and another 4.87 seconds in the commitment hook. The hook alone took 23.2% as long as the ledger work in that process. The slowest update was 80.42 ms. The stake tree was rebuilt once at the boundary after its initial construction.

## Operator cost

| Process | Ledger timer | Whole process | Peak macOS footprint | Peak RSS | Cumulative heap allocations |
| --- | ---: | ---: | ---: | ---: | ---: |
| Baseline | 10.71 s | 94.72 s | 10.25 GB | 3.53 GB | 120.54 GB |
| Combined | 21.02 s | 151.86 s | 16.41 GB | 4.61 GB | 148.62 GB |
| Audit | 38.45 s | 402.18 s | 24.66 GB | 3.39 GB | 187.72 GB |

The combined process took 57.14 seconds longer and its peak footprint was 6.16 GB higher. Building the initial UTxO index took 37.03 seconds. Wall time also includes loading the checkpoint, advancing to the window and shutting down. The audit additionally recomputed stake every block, exported the index and performed a second full scan.

These are single observations on a 16 GB Apple M5 running macOS 26.4, GHC 9.6.7 and consensus 5.5. The machine swapped and other work ran concurrently. RSS measures resident memory and can understate demand under pressure. Cumulative allocations include memory reused by the garbage collector. The ledger timer itself nearly doubled between the baseline and combined runs. The direct hook timing misses those indirect effects. These measurements cannot establish a steady-state sync penalty or a production RAM requirement.

The audit and combined runs produced identical roots throughout the window. During the audit the hook median was 4.51 ms and p95 was 38.88 ms. Use the combined run for the first estimate of ordinary operation.

## What was checked

The independent Python implementation recomputed all 1,024 transaction roots from the original block CBOR. It reconstructed both stake roots from the starting checkpoint. Epoch 674 had 2,809 pools with active stake. At slot `206236815` the count became 2,807. All block roots recombined correctly. Stake stayed constant on each side of the boundary.

The final UTxO set had 10,734,520 entries. The incremental root matched a fresh scan of the ledger tables. Rebuilding from the exported index also gave the same root. The Haskell tests cover updates, rollback and replay, invalid membership paths and a shared Python vector. The sample block reapplication timer returned zero. It cannot establish a rollback cost. Fork switching and keeping rollback history remain unmeasured.

## Index and proof costs

The flat index takes 66 bytes per live output. The final export used 708,478,320 bytes. That is one current index, with no history or output bodies. The audit run took 36.72 seconds to export it and 132.43 seconds to rebuild the root from the final tables. On the older downloaded checkpoint a [standalone run](results/index.json) measured 756 MB of live heap after collection and 2.01 GB peak footprint for the index builder. Those measurements exclude the node.

| Claim at slot `206246905` | Local path | Path with two other roots | Median Python verification |
| --- | ---: | ---: | ---: |
| Transaction ID | 217 B | 281 B | 8.33 µs |
| Unspent output | 3,216 B | 3,280 B | 19.92 µs |
| Pool weight | 409 B | 473 B | 12.92 µs |

Sizes exclude the claimed data, block context and transport framing. These are three individual examples. The [verification benchmark](results/verification.json) checks the same decoded claim 10,000 times and recomputes the top root. Its timer excludes JSON decoding and header authentication.

On the downloaded snapshot, the median output path was 3,282 bytes at depth 18. At depth 22 it would be 968 bytes. The [bucket analysis](results/buckets.json) weights each output equally. Increasing depth also means more branches to store. It does not bound worst-case bucket sizes. All outputs from one transaction share a prefix.

## Scope

The [measurements and compressed traces](results/) and [reproduction steps](REPRODUCE.md) cover one short mainnet window. The newer consensus branch was build-checked only. Before considering a consensus rule, repeat over full epochs on dedicated hardware, test chain switches, measure persistent storage and sync, and define portable output encodings and authenticated header bootstrap. No mainnet header authenticates the [example proof](results/example.json).
