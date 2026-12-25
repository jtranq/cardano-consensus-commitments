# Replaying the same competing Cardano blocks

The [live fork trial](VALIDATION.md) saw a 21.303 ms validation p99 increase on one relay. In that experiment the enabled and control nodes saw different arrivals. In the local follow-up one machine's wall clock also moved relative to the runtime clock. Can we reproduce a validation penalty with the arrival order fixed and measure where the time goes?

## Results

**Replaying identical arrivals did not reproduce the UK relay’s 21.303 ms increase. The 1 ms limit remains unproven.** Without the extra commitment and ledger timing markers, two of six pairs exceeded 1 ms from the first ledger push. One of six exceeded it from the last push, the interval used in the live trial. Identical controls also differed by more than 1 ms. This test leaves the cause of the distributed delay open.

All 36 processes selected the expected tip after every arrival, including 4,680 switches across 41,616 arrivals. The independent Python implementation reproduced the commitments on 1,026 main blocks and all 130 competing blocks using the recovered pool weights. Repetitions reuse the same signed inputs. The four short private epochs use simple payments and omit mainnet script execution and network traffic.

The table reports medians of six p99 differences in milliseconds. Parentheses give the smallest and largest differences. A positive value means the enabled run or the second control took longer than the first control in the same round. The [original plan](https://github.com/jtranq/cardano-consensus-commitments/commit/59f1c50bf59d93feadd8318c4cc1aeddd7b3e38a) and the [second build](https://github.com/jtranq/cardano-consensus-commitments/commit/eb9b7b2dfdfcb11732c1133660ece5638e5b5fb2) were specified before Linux timing.

| Interval | Enabled minus control | Identical controls |
| --- | ---: | ---: |
| First push, all markers | +0.336 (−1.985 to +1.299) | +1.703 (−1.000 to +2.471) |
| Last push, all markers | +0.704 (−1.985 to +2.260) | +1.514 (−0.209 to +2.487) |
| First push, fewer markers | −0.428 (−1.908 to +1.723) | −0.966 (−1.584 to −0.348) |
| Last push, fewer markers | −0.0001 (−1.908 to +2.362) | −0.288 (−1.584 to +1.647) |
| Ordinary extensions, fewer markers | −0.590 (−2.804 to +0.409) | −1.513 (−3.167 to +0.828) |
| Branch switches, fewer markers | −4.215 (−6.521 to +0.163) | −3.095 (−5.636 to +3.747) |

Each process made 1,026 candidate decisions. The p99 for the 130 switches alone is the second slowest observation. The repeated controls show why a negative difference here gives little evidence of a speedup. With fewer markers the p99 for the selection change itself rose at most 0.013 ms. The median elapsed time difference for the entire process including startup and shutdown was +29 ms. Each process ran for about 1.8 seconds and read local files. This does not measure synchronization overhead.

### What happened during slow validations

The 11 slowest candidates per process give 396 observations across both builds. All 108 forced reward completions fell in this group. Garbage collection overlapped at least 1 ms of 269 observations and more than half the duration of 53. These counts overlap. They do not identify which allocations triggered a collection. Of the 396 observations, 111 involved a branch switch.

Across the six enabled processes with all markers the p99 of the measured commitment work ranged from 0.084 to 0.137 ms. None of their 66 slow candidates spent 1 ms inside the commitment markers. This measurement excludes indirect effects such as collection pauses later in the block.

### Allocation and peak memory

The [paired results](results/readiness/fork-replay/summary.json) distinguish the cumulative bytes allocated during a run from peak resident memory. The memory target applies to peak usage. With fewer markers the median enabled process allocated 4.12 GB over its lifetime and peaked at 245 MB resident.

| Median paired change | All markers | Fewer markers | Identical controls with fewer markers |
| --- | ---: | ---: | ---: |
| Allocation on the validation thread between first push and valid candidate | +4.15% | +3.27% | −0.0004% |
| Whole process heap allocation | +2.28% | +1.81% | −0.013% |
| Peak resident memory | −1.55% | −1.34% | −0.92% |

No enabled pair exceeded the 2% peak memory limit. The largest increase was 0.40%. Identical controls differed by up to +7.40%, so a live node memory claim would be premature. With fewer markers the validation thread allocated 72.19 MB more at the median. The change ranged from +3.2706% to +3.2730%. This was the most repeatable cost.

After timing we compared the 130 empty siblings to look for the source of that allocation. All six marked runs agreed on the 638 slots where the node prepared part of the next stake root. We used those slots to group the runs with fewer markers. For each slot we took the median of six paired differences and then the median across slots in the group.

The 72 siblings with preparation allocated an extra 64,736 bytes each at the median. The other 58 allocated an extra 5,124 bytes. Both groups had zero median difference between identical controls. The first block separately allocated an extra 10.81 MB while building the initial root. The [preparation loop](https://github.com/jtranq/ouroboros-consensus/blob/ffb274155a356fc5444ecaaccbe5dd15733a2637/ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Ledger/Commitment.hs#L93-L112) processes up to 16 pools per block. Reducing its temporary allocations is worth testing on the same schedules. The groups cover different slots and cannot establish that preparation caused the live delay.

### Host and cost

Both builds ran on one rented AMD Ryzen 9 7900 host running x86-64 Linux 6.8.0-149 with GHC 9.6.7. CPUs 6 and 7 were on different physical cores. The cgroup disabled swap. We saw no change in host swap counters or cgroup throttling counters during any run. Other workloads could still share the host. The first build attempt required rebuilding the static native libraries with `-fPIC`. Both rehearsals were excluded. All planned measurements completed. The provider charged $0.134 in total including $0.125 for compute, $0.008 for disk and $0.001 for transfer. The host was destroyed after export.

## Design before timing

Use the [compact implementation](LONG-SYNC.md) with the [fixed workload](SCHEDULE.md). Generate a private enabled chain and a disabled chain once. Use the same 8,919 signed payments, 2,875 initial pool weights, 1,026 main blocks at 42-slot intervals and four private epochs in both. Each epoch lasts 14,000 slots. The active slot coefficient is one and the security parameter is 700. Check that both modes have identical transaction bodies, slots and parent relationships. The two networks have different genesis hashes and signed headers. Within a mode require byte-identical blocks across repetitions.

At each positive height divisible by eight and at the first height of each new epoch, first deliver an empty sibling signed for the preceding slot. Deliver the next main block before its parent. The sibling should remain selected. Then deliver the parent. The longer branch should cause a one-block rollback and two ledger pushes. Check the tip after every arrival and require explicit switch events. These 130 switches include a change of branch from the previous epoch at slot 42,000. This schedule tests short forks. It does not reproduce a particular live fork.

Use six rounds. Each round uses a control, a second identical control and an enabled replay. Cover each permutation once in lexicographic order of the labels `off`, `on`, `repeat`. Start each replay in a fresh process and database on the same two Linux CPUs with swap disabled. Use two GHC capabilities and a 512 MiB heap limit. Record CPU and memory conditions. Separate build checks and rehearsals from measured runs. Keep failed measurements visible.

Measure each candidate from its first ledger push to `ValidCandidate`. Separately report the interval from its last push to that endpoint for comparison with the live trial. Include all candidates, even those later orphaned. Compute p99 per process by nearest rank. Compare enabled p99 against control p99 and report the median and range of the six paired differences. Also compare the two identical controls. Report ordinary extensions and switches separately.

Use GHC event time for ledger application, forced reward completion, commitment computation, selection and collection pauses. Count only the union of overlapping collection intervals. Record the chain selection thread's allocation counter and whole-process heap allocation and peak resident memory. Check the same thread before subtracting counters. The trace itself has a cost. Correlation with a collection cannot identify which allocation caused it.

This experiment isolates validation in ChainDB. It excludes network transport, live forging and synchronization. It cannot certify the [mainnet acceptance criteria](READINESS.md).

## Checking the cost of the markers

The local rehearsal reproduced the selected tip after each arrival. It also recorded the three forced reward completions. Before the Linux comparisons we added a sensitivity check. Repeat all six rounds with the same source, binary options and inputs except for disabling the ledger application and commitment phase markers in the consensus package. Keep the ChainDB, allocation, collection and reward measurements. Run the original design first and report the two builds separately. Commitment markers run more often with the feature enabled and can change allocation and collection timing themselves.

The [ledger marker](https://github.com/jtranq/cardano-ledger/commit/1b9b2ad0b4ff6af299258bd370cfe0d0a25ba11d) is off by default. The [block exporter and replay driver](https://github.com/jtranq/ouroboros-consensus/commit/ffb274155a356fc5444ecaaccbe5dd15733a2637) are confined to the database synthesizer. The inputs contain signed blocks and public genesis configuration. Replaying them requires no signing keys.

## Reproduction

Use the [Python dependencies](READINESS.md#reproduce-the-replay) to check the [exported schedules and event records](results/readiness/fork-replay) from the repository root. The checker verifies the payment signatures and reconstructs every body hash. It checks parent links, the main and competing commitments against recovered stake snapshots, all adoption events and the timing arithmetic. Node replay performs KES and ledger validation. The Python checks do not independently execute the reward or stake rules.

```sh
out=results/readiness/fork-replay
(cd "$out" && shasum -a 256 -c SHA256SUMS)
python3 readiness/fork_compare.py "$out"
```

To run the experiment again use a fresh Linux build directory and the [native build prerequisites](REPRODUCE.md#build-and-acquire-the-fixture). Use GHC 9.6.7 and Cabal 3.12.1.0. Install the Protocol Buffers compiler and development packages for Snappy and liburing. For static libraries build the Cardano fork of libsodium and libsecp256k1 with `-fPIC`. Put their `pkg-config` files and BLST's on `PKG_CONFIG_PATH`. On Linux the examples below assume the pinned libsodium provides the VRF functions directly.

Use Bash and select two allowed CPU numbers on separate physical cores. The machine or its cgroup must have swap disabled. Each fresh replay uses the same exported schedule. The runner excludes the rehearsal. The second build keeps the reward and ChainDB markers. Verify the results with the same checker.

```sh
set -eu
umask 077
build="$PWD/.work/replay-build"
lab=$(mktemp -d)
cp results/readiness/{traffic.csv,weights.json} "$lab/"
out="$lab/evidence"
mkdir "$out"
cp results/readiness/fork-replay/*.cbor.gz "$out/"
python3 readiness/fork_schedule.py "$out" --unpack "$lab/data"
bash devnet/build.sh "$build" fork-replay
cp "$build/scheduled" "$build/marked"
cpus=6,7
run_series() {
  taskset -c "$cpus" python3 readiness/fork_runner.py "$build/$1" "$lab/data" "$lab/test-$1" --smoke
  taskset -c "$cpus" python3 readiness/fork_runner.py "$build/$1" "$lab/data" "$out/$1"
}
run_series marked
(
  cd "$build"
  sed -i 's/flags: +commitment-trace/flags: -commitment-trace/' cabal.project
  opts=(--enable-optimization=1 --disable-benchmarks --disable-documentation
        --disable-library-profiling --disable-executable-profiling)
  cabal build exe:db-synthesizer "${opts[@]}"
  cp "$(cabal list-bin exe:db-synthesizer "${opts[@]}")" reduced
)
run_series reduced
python3 readiness/fork_compare.py "$out" --write
python3 readiness/fork_compare.py "$out"
```

To generate new private blocks use a short path for sockets. Supply the [compact node without extra markers](LONG-SYNC.md#reproduction) as `$node` and use `cardano-cli` 11.7.0.0. Keep the private workspace separate from the export. The generator recovers active pool weights by restarting the node on the signed main chain at each epoch. Disposable keys change the hashes between generations.

```sh
private=$(mktemp -d /tmp/cc-replay-XXXXXXXX)
cp results/readiness/{traffic.csv,weights.json} "$private/"
python3 readiness/fork_schedule.py "$private/export" \
  --generate "$build/marked" "$node" "$(command -v cardano-cli)" "$private/work" \
  --unpack "$private/data"
```
