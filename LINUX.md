# Private network trials without swap

The [Mac experiment](ISOLATION.md) showed occasional large differences in validation latency and peak resident memory. The host also swapped memory during the experiment. To find out whether the differences persist we repeat the comparison in a Linux cgroup with swap disabled. We also build the same source without the extra GHC event markers.

**Removing swap and commitment tracing did not resolve the validation and memory misses.** In the two plain-build comparisons the largest validation p99 increases were 4.718 ms and 3.926 ms. Peak resident memory rose by up to 4.39% and 6.66%. Forging stayed within the proposed limit. One of four cold synchronization comparisons exceeded the limit.

We ran the [published design](https://github.com/jtranq/cardano-consensus-commitments/blob/8822cfb61ae6755f944ffc599a1bc08149eb80c0/LINUX.md) on one Vast.ai Linux host. A Ryzen 9 7900 provided 12 physical cores. We used one hardware thread per core and a container with a 119.95 GiB memory limit. The rental covered the full advertised machine. We could not independently exclude host background activity. Both [plain](results/readiness/linux-plain/environment.json) and [trace](results/readiness/linux-trace/environment.json) runs recorded zero host swap traffic and zero CPU quota throttling. The cgroup prohibited swap throughout.

The [fixed schedule follow-up](SCHEDULE.md) compares both cache representations with the same signed workload.

## Live node results

Each of 16 runs processed 8,919 synthetic payments in 1,026 measured blocks. The producer and two relays agreed on each measured header sequence. An independent Python implementation checked the selected rule in all three databases. Across both builds we observed all 16,416 forging and 49,248 validation intervals.

The table reports changes from the baseline in each pair using the [plain build](results/readiness/linux-plain/summary.json). Each latency is the difference between two p99 values. The last column uses the largest increase across the three processes. The near and far links simulate round trips of 90.84 ms and 209.39 ms.

| Pair | Mode | Forging | Producer validation | Near validation | Far validation | Largest peak RSS increase |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 0 | Transactions | +0.093 ms | +0.715 ms | +2.129 ms | −2.023 ms | 3.47% |
| 0 | Stake | −0.086 ms | +2.456 ms | +0.675 ms | −3.674 ms | 3.45% |
| 0 | Combined | 0.000 ms | +4.718 ms | +4.131 ms | −3.001 ms | 4.39% |
| 1 | Transactions | +0.167 ms | −1.972 ms | +4.193 ms | +0.942 ms | 6.37% |
| 1 | Stake | +0.041 ms | −0.936 ms | +5.307 ms | +2.373 ms | 4.76% |
| 1 | Combined | +0.084 ms | −1.817 ms | +0.855 ms | +3.926 ms | 6.66% |

In pair 0 the producer went from 11.459 to 16.177 ms at p99. In pair 1 it went from 15.258 to 13.441 ms. The slowest regression moved to the far relay. The changing direction and the misses in both single-input modes make it difficult to attribute the differences to either subtree.

Peak RSS rose on all six combined processes. The largest increase was on the near relay in pair 1, from 392.6 to 418.8 MiB. GHC maximum residency also rose by 3.52% to 4.51% across these processes. Cumulative heap allocation ranged from a 2.72% decrease to a 3.54% increase. These measure different things. A useful next test is to compare live heap contents and garbage collection pauses at fixed block heights using the same schedule and block packing.

No new database was required. The [database inventory](results/readiness/linux-plain/database.json) had the same file groups within each role. The header field adds 34 bytes per block or 34,884 bytes per measured chain. Database sizes also depend on snapshots and trailing blocks.

## Synchronization

All [32 fresh peers](results/readiness/linux-plain/catchup.json) reached the audited tip and active stake root at 1,026 blocks. The last column compares the largest peer RSS in four repetitions of each mode.

| Pair | Link | Baseline median | Combined median | Time change | Peak RSS change |
| --- | --- | ---: | ---: | ---: | ---: |
| 0 | Near | 4.119 s | 4.220 s | +2.46% | +1.45% |
| 0 | Far | 8.802 s | 8.793 s | −0.10% | −6.28% |
| 1 | Near | 4.170 s | 4.137 s | −0.79% | +1.22% |
| 1 | Far | 8.825 s | 8.681 s | −1.63% | −2.04% |

The first near-link comparison exceeded the 1% limit. Four repetitions per mode and link leave substantial uncertainty. The simulated links share one system. They cannot replace the [three-host experiment](WAN.md) or establish a speedup.

## Epoch boundaries and slow blocks

The [trace build](results/readiness/linux-trace/summary.json) had a prepared stake root at all five combined epoch transitions. Every validator recorded one initial cache miss and 1,025 hits. In the plain build the first combined forge at startup took 2.520 and 3.076 ms. The first forges at the six subsequent boundaries took 0.090 to 0.490 ms.

Summing the marked commitment and preparation intervals per block gave a validation p99 of 0.078 to 0.102 ms across the six traced combined processes. Nine of 6,156 sums reached 1 ms. Six were cold starts. The other three included preparation intervals of 2.527, 16.698 and 11.502 ms. Garbage collection overlapped each for at least 97% of its duration. One forging interval for combining roots also overlapped a collection for 2.169 ms. Overlap alone cannot tell us what triggered a collection.

As an exploratory check we compared blocks with equal heights, epochs, body sizes and identical ranges of the shared payment sequence. This retained 608 and 751 blocks in the two plain pairs. The largest validation p99 increases were 4.845 and 0.321 ms. The subset excludes different blocks in each pair and still has different slot timings. The full comparisons above remain the basis for assessing the limits.

All [600 cold stake constructions](results/readiness/linux-trace/pools.csv) agreed with Python and the archived 30 mainnet roots. Median time fell from 1.889 ms for a proof tree to 1.724 ms for a streaming root. Median allocated bytes fell from 10,924,792 to 9,341,360. This measures reconstruction from decoded pool rows. The [30-epoch ledger replay](PILOT.md) used an earlier build. The new private runs use 2,875 epoch 640 pool weights, compressed epochs and synthetic payments. They do not reproduce the size of mainnet ledger state or script execution.

## Recovery

The [short-epoch test](results/readiness/linux-trace/partial.json) verified 116 blocks across two boundaries with no completed preparation. The [rejection and recovery tests](results/readiness/linux-plain/scenarios.json) rejected both a missing field and a signed root for the wrong network before adoption. The node restarted from a snapshot and progressed from height 35 to 47. It also switched branches across a boundary after rolling back 17 blocks.

Three [stake-changing forks](results/readiness/linux-plain/divergence.json) rolled back 55, 73 and 60 blocks. Each removed a 100 ADA payment. Every restart recovered the winning tip and stake root.

## Check the results

The [build record](results/readiness/linux-builds.json) identifies the binaries, compiler flags for commitment tracing and source revisions. The commands below verify the exports, recompute the summaries and print the exploratory comparisons. Repeating the independent checks against the original block bytes requires a fresh run.

```sh
(cd results/readiness/linux-plain && shasum -a 256 -c SHA256SUMS)
(cd results/readiness/linux-trace && shasum -a 256 -c SHA256SUMS)
python3 readiness/linux_report.py results/readiness/linux-plain
python3 readiness/linux_report.py results/readiness/linux-trace --trace
python3 readiness/linux_tail.py results/readiness/linux-plain
python3 readiness/linux_tail.py results/readiness/linux-trace
```

## Design

Keep the [original criteria](READINESS.md) for the combined mode. Synchronization time must increase by less than 1%. Forging and validation p99 must each increase by less than 1 ms. Peak RSS must increase by less than 2%. No additional persistent database is allowed. Report each pair and role separately. A single host with delayed local connections cannot establish readiness for deployment.

Use the [four private network rules](ISOLATION.md#diagnostic-design) and the same workload. Run baseline, transactions, stake and combined in that order and then in reverse. Run the trace build first. Repeat with a plain build and newly generated credentials. Use the plain build for end-to-end comparisons. Only the trace build can measure individual phases. The two builds each use identical payment bytes across all eight runs. Block leadership and packing can vary. Use the same CPU affinity for both builds. Record the host swap counters and cgroup limits around each trial.

Use the plain build for fresh synchronization. A source can forge empty blocks while its relays stop. Serve exactly the first 1,026 blocks from each baseline and combined chain. Check that no payment was omitted. Replay those bytes from genesis on the source. Require the new peer to recover the audited tip and stake root. Time the interval from the first data on the link through candidate validation at the tip. Run four alternating repetitions per pair and link. Report the median elapsed time and maximum peak RSS across repetitions.

## Reproduction

Use the [build prerequisites](WAN.md#reproduction) and the mainnet pool rows from the [historical replay](READINESS.md#reproduce-the-replay). Run in a Linux cgroup with `memory.swap.max` set to zero. Check `lscpu -p=CPU,CORE` and adapt the affinity mask to include one logical CPU per physical core. Use an empty private work directory. Keep the node databases until the audits finish. The work directory contains private test credentials.

```sh
set -eu
work=$(mktemp -d)
cli=$(command -v cardano-cli)
out="$work/results"
mkdir "$out"
cp results/readiness/0-on.csv "$out/"
trace="$out/linux-trace"
plain="$out/linux-plain"
bash devnet/build.sh "$work/trace" trace
(cd "$work/trace" && cabal build exe:commitment-pair)
bench=$(cd "$work/trace" && cabal list-bin exe:commitment-pair)
taskset -c 0-11 python3 readiness/linux_trial.py "$work/trace/honest" "$cli" \
  results/readiness "$trace" "$work/lab" --trace
taskset -c 0-11 python3 readiness/pool_cost.py "$bench" "$data/measure/0-on.pools" \
  "$out/0-on.csv" "$trace/pools.csv"
python3 readiness/partial_epoch.py "$work/trace/honest" "$cli" results/readiness "$trace/partial.json"
python3 readiness/linux_report.py "$trace" --trace --write

bash devnet/build.sh "$work/plain" precompute
taskset -c 0-11 python3 readiness/linux_trial.py "$work/plain/honest" "$cli" \
  results/readiness "$plain" "$work/lab2"
python3 readiness/linux_report.py "$plain" --write
python3 devnet/scenarios.py "$work/plain/honest" "$cli" "$(command -v cardano-node)" \
  "$work/plain/incompatible" "$plain"
python3 readiness/divergence.py "$work/plain/honest" "$cli" "$plain"
```
