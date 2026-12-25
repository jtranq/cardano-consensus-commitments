# Private network trials without swap

The [Mac experiment](ISOLATION.md) showed occasional large differences in validation latency and peak resident memory. The host also swapped memory during the experiment. To find out whether the differences persist we repeat the comparison in a Linux cgroup with swap disabled. We also build the same source without the extra GHC event markers.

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
