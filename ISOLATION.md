# Preparing the next epoch's stake commitment

An epoch can start with two competing blocks. Each producer needs the active stake root before signing its own header. Building the tree at that instant puts all the work on the first forge. The [three-host pilot](WAN.md) found slow first forges and could not separate cache misses from other work.

See the [single-host Linux repeat](LINUX.md) for the same experiment without swap and the additional comparison with timing markers compiled out.

## Local results

**The node had a prepared root at all six epoch transitions in the two combined runs.** Forging p99 increased by 0.143 ms and 0.151 ms. The tests still exceeded the proposed validation and memory limits. This is a local diagnostic experiment. It does not repeat the three-host synchronization trial.

### Cold stake construction

We built each of 30 mainnet stake roots ten times with each implementation. All 600 results matched both the independently computed roots and the [archived replay](results/readiness/0-on.csv). The [samples](results/readiness/isolation/pools.csv) measure elapsed time and cumulative heap allocation per construction from decoded rows.

| Median per epoch | Proof tree | Streaming root | Reduction |
| --- | ---: | ---: | ---: |
| Time | 3.470 ms | 2.996 ms | 13.6% |
| Bytes allocated | 10,924,792 | 9,341,360 | 14.5% |

This isolates construction from ledger processing. Heap allocation counts bytes allocated over time. Peak resident memory is measured separately for the live nodes.

### Four private networks

We followed the [published design](https://github.com/jtranq/cardano-consensus-commitments/blob/ef2cfdc/ISOLATION.md). All eight runs contained 1,026 measured blocks and all 8,919 payments in order. The producer and both relays stored the same [measured header sequence](results/readiness/isolation/chains.json) within each run. Python checked the selected commitment rule in all three databases. Every measured block had a forging interval and all three validation intervals.

| Pair | Mode | Forging p99 | Producer validation p99 | Near relay validation p99 | Far relay validation p99 |
| --- | --- | ---: | ---: | ---: | ---: |
| 0 | Baseline | 0.626 ms | 17.310 ms | 18.796 ms | 19.290 ms |
| 0 | Transactions | 0.704 ms | 19.610 ms | 20.664 ms | 18.491 ms |
| 0 | Stake | 0.576 ms | 17.810 ms | 19.622 ms | 22.645 ms |
| 0 | Combined | 0.769 ms | 17.708 ms | 21.272 ms | 17.503 ms |
| 1 | Combined | 0.781 ms | 16.919 ms | 21.422 ms | 26.352 ms |
| 1 | Stake | 0.683 ms | 25.046 ms | 21.957 ms | 25.188 ms |
| 1 | Transactions | 0.738 ms | 14.965 ms | 19.333 ms | 24.656 ms |
| 1 | Baseline | 0.630 ms | 16.486 ms | 24.332 ms | 21.418 ms |

The first combined forge at startup took 3.449 and 3.778 ms. Every subsequent epoch's first forge took 0.141 to 0.222 ms. Both combined runs recorded one initial miss and 1,025 hits per validator. The stake-only runs also had no misses after startup. The [forced fallback test](results/readiness/isolation/partial.json) crossed two short boundaries without finishing any root in advance. All 119 headers verified, including the 100 ADA change to active stake.

The [phase data](results/readiness/isolation/summary.json) separates transaction hashing, cache lookup or rebuild, root combination and the next epoch's preparation. Summing these marked validation intervals per block before taking p99 gave 0.147 to 0.191 ms across the six combined-mode processes. Individual slots can still take longer. Ten of 6,156 combined validation samples spent at least 1 ms in the marked intervals, including all six initial cold builds. The intervals include any overlapping runtime pauses and instrumentation. They exclude ledger application and work outside the markers.

The largest combined increase in end-to-end validation p99 was 2.476 ms on the near relay in pair 0 and 4.934 ms on the far relay in pair 1. The far relay's ledger application p99 also rose from 14.901 to 21.716 ms in pair 1. These percentiles can describe different blocks. Subtracting them would not isolate the cause. Look next at tail blocks with matched inputs, GC overlap and scheduling delays.

The largest combined increase in peak RSS was 0.55% in pair 0 and 11.33% in pair 1. The baseline producer's peak fell from 394.5 to 357.5 MiB between rounds while the combined producer's peak rose from 392.5 to 397.9 MiB. The [database layout](results/readiness/isolation/database.json) stayed the same within each role. The signed field still costs 34 bytes per block.

All processes shared a 16 GiB Apple M5 running macOS 26.4. The host recorded swap activity during the run. Each node used two GHC capabilities with a 512 MiB heap cap. The relays used simulated round trips of 90.84 and 209.39 ms. Leadership, elapsed time, block packing and the number of epoch boundaries varied across runs. The compressed phase traces store slot, phase, start and end in process-relative nanoseconds. GC windows and process resource counters include startup and shutdown. The trace build adds overhead. Neither these timings nor the earlier Linux replay demonstrate compliance with the full acceptance criteria.

### Recovery and rejection

The uninstrumented build [rejected both invalid headers](results/readiness/isolation/scenarios.json) before adoption. One omitted the field. The other signed the digest for the wrong network. We reused the pilot's incompatible fixture and stock release as peers. The snapshot test progressed from height 35 to 47. A competing chain rolled back 14 blocks across an epoch boundary.

Three additional [stake-changing forks](results/readiness/isolation/divergence.json) rolled back 48, 66 and 67 blocks. Each removed a 100 ADA payment. After each switch and restart the node recovered the winning block hash and stake root. The new fork tests ran with an in-memory cache and the original snapshot encoding.

### Check the published measurements

The [environment record](results/readiness/isolation/environment.json) includes the source revisions, binary digests, run order and host swap counters. The report recomputes statistics from exported measurements and checks the cold stake digests against the earlier replay. Repeating the header checks requires the node databases from a fresh run.

```sh
(cd results/readiness/isolation && shasum -a 256 -c SHA256SUMS)
python3 readiness/isolation_report.py results/readiness/isolation
```

## Implementation

The [ledger library](https://github.com/jtranq/cardano-ledger/commit/241b6e53af5721e3bc0934fc19e558c5ea8ba688) hashes ordered pools using a running count, the previous key, a checked stake sum and at most one digest per subtree size. Adjacent completed subtrees merge left to right. At the end the smallest outstanding subtrees merge first to preserve the existing rule for odd counts. This computes the same BLAKE2b-256 root without retaining proof paths. A proof server can still use the original tree builder.

In [Conway's epoch rule](https://github.com/jtranq/cardano-ledger/blob/4d36cc26f1bd9542db73623119b2f80476ee0d35/eras/conway/impl/src/Cardano/Ledger/Conway/Rules/NewEpoch.hs#L174-L188), the outgoing state's `ssStakeMarkPoolDistr` becomes the next active `nesPd`. The [consensus fork](https://github.com/jtranq/ouroboros-consensus/commit/190331c15fd401472fcbb68a40034fde99bc68dd) consumes up to 16 entries from that ordered map per applied block after the current commitment has passed validation. This spreads 2,875 pools over 180 blocks. The batch size is an implementation choice. Neither it nor the progress changes the header bytes or the validity rule.

Each ledger version holds its own active root and progress. A rollback restores both with the parent. A tick can promote a completed digest only for the immediate successor of its source epoch. If work is incomplete, the epoch jumps, or the node reloads a snapshot, the next check uses the active distribution directly. Preparation never trusts a peer's digest. The cache stays out of the snapshot and requires no new database.

## Diagnostic design

Keep the [original acceptance criteria](READINESS.md) unchanged. Synchronization must increase by less than 1%, forging and validation p99 by less than 1 ms each and memory by less than 2%. No extra persistent database is allowed. A deployment assessment still requires at least 30 consecutive mainnet epochs and representative multi-node tests with realistic network conditions, state and script execution.

Build one diagnostic executable. Run the same 8,919 synthetic payments and epoch 640 pool weights on a local producer and two relays with independent simulated paths. Use the [original local workload](READINESS.md#private-network-design) and fresh databases. Run the following configurations in order and then reverse the order. Use the same keys and transaction bytes across modes. The network magic selects the rule. A signed header cannot select a weaker check.

| Mode | Private magic | Signed field |
| --- | ---: | --- |
| Baseline | 20261225 | Absent |
| Transactions | 20261226 | Transaction root and 32 zero bytes |
| Stake | 20261227 | 32 zero bytes and active stake root |
| Combined | 20261224 | Both roots as in the original private network |

The last three modes combine the two inputs into one context-bound digest. They each add 34 bytes. The single-subtree modes exist only to measure cost. Measure the transaction computation, active stake cache hits and misses, preparation batches and combination separately. Record the ledger transition to the outer result constructor, the existing end-to-end trace intervals, garbage collection intervals, total heap allocation, RSS and database layout. Timing markers add work. These runs help attribute costs and cannot establish acceptance.

## Reproduction

Use the [build prerequisites](WAN.md#reproduction) with Python 3.11 or newer. Each build uses a fresh directory. The trace build enables GHC event markers. The plain build compiles them out.

```sh
plain="$PWD/.work/plain"
trace="$PWD/.work/trace"
cli="$(command -v cardano-cli)"
lab=$(mktemp -d /tmp/cc-phase-XXXXXXXX)
out="$PWD/.work/diagnostics/isolation"
mkdir -p "$(dirname "$out")"
cp results/readiness/0-on.csv "$(dirname "$out")"
bash devnet/build.sh "$plain" precompute
bash devnet/build.sh "$trace" trace
python3 readiness/testnet.py "$trace/honest" "$cli" results/readiness "$out" \
  --isolate --trace --rounds 2 --work "$lab/network"
python3 readiness/audit_network.py "$lab/network" "$out" --isolate --rounds 2
python3 readiness/partial_epoch.py "$trace/honest" "$cli" results/readiness "$out/partial.json"
python3 devnet/scenarios.py "$plain/honest" "$cli" "$(command -v cardano-node)" "$plain/incompatible" "$out"
python3 readiness/divergence.py "$plain/honest" "$cli" "$out"
```

Use the active pool rows from the [historical replay](READINESS.md#reproduce-the-replay) in `$data/measure/0-on.pools`. Build the benchmark against the same pinned library. We linked the local Mac builds with the Cardano libsodium archive. If using that archive, include the same linker option in both Cabal commands. Each sample evaluates a cold digest from decoded pool rows. Alternate the order of the two implementations over ten rounds. Check both against Python and the published per-epoch roots.

```sh
(cd "$trace" && cabal build exe:commitment-pair)
bench=$(cd "$trace" && cabal list-bin exe:commitment-pair)
python3 readiness/pool_cost.py "$bench" "$data/measure/0-on.pools" results/readiness/0-on.csv "$out/pools.csv"
python3 readiness/isolation_report.py "$out" --write
python3 readiness/isolation_report.py "$out"
```
