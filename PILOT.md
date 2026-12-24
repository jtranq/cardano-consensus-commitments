# Linux replay pilot

The [first 30-epoch run](READINESS.md) produced identical commitments across implementations. Its control and enabled processes both used more memory than the host had available. A repeat should give the ledger room to stay in memory and use the optimized transaction root calculation inside full ledger validation.

**This is a prospective protocol. There are no cloud results in this document.** One host can measure local replay. It cannot establish network synchronization cost, forging latency or behavior across independent machines.

## Question and comparison

Does the root-only implementation add less than 1% to elapsed full replay time on a dedicated 64 GiB Linux machine? Also report the change in validation p99 against 1 ms and the change in peak process RSS against 2%. A separate signed-header test must establish the costs of forging, download and validation of the extra field.

Build the [analyser](https://github.com/jtranq/ouroboros-consensus/commit/d8de23fc89876306626142939ebb77d56ca8e942) once against the [optimized library](https://github.com/jtranq/cardano-ledger/commit/a8b7fab0d7562ef4df1800e7222a1d5aa86bd1ee). Each fresh process opens the same checkpoint at the end of epoch 639. It fully validates the next 638,103 blocks through the end of epoch 669. The [input manifest](readiness/inputs.sha256) pins the compressed archives and configuration. Source data and independent checks are described in the [mainnet report](READINESS.md#what-the-mainnet-replay-measures).

The control performs the same ledger work and writes equal-width diagnostic samples with zero digests. The candidate computes the transaction root without constructing a proof trie. It builds the stake tree on the first block of each epoch. Both use the same executable and runtime settings. The time spent loading the checkpoint is excluded from the primary clock and included in the secondary process clock.

## Procedure fixed before measurement

Use a fresh Linux server with 8 dedicated vCPUs, 64 GiB RAM and 200 GiB local disk. Record the instance class and region. Save the toolchain versions and Cabal build plan with the run. Keep other workloads off the machine. Check for memory limits and leave swap disabled. The pilot records the binary and input manifest hashes, architecture, CPU model, available CPU count, kernel, memory and host counters. Use the same GHC runtime options as the earlier replay, including one capability. The extra cores primarily help with compilation.

First run 128 blocks with the original proof builder and then the root-only code. The slot, epoch, all three digests and complete pool balances must match. Discard their timings. Leave the operating system page cache in place between processes. The stake cache starts empty every time. Make four full passes in the order below.

| Pair | First process | Second process |
| --- | --- | --- |
| 0 | Control | Optimized |
| 1 | Optimized | Control |

Keep every completed process and retain diagnostics for incomplete ones. Stop if any measured interval has swap input or output, if the binary changes, if the process fails, or if the time allowance is exhausted. Report host major faults and CPU steal time for each interval. A major page fault can involve an ordinary file, so it alone does not establish swap activity. A clock interruption, restart or missing interval makes the affected comparison inconclusive. Report that failure and identify any new attempt separately.

Both enabled runs must reproduce all 30 [published sequence digests](results/readiness/0-on.csv). Each digest covers the ordered slots and combined commitments of one epoch. Independently recompute the trees in Python, check the first active distribution against the checkpoint and compare every positive pool balance to the reference data. All four pool exports must agree byte for byte.

## Analysis and reporting

For each pair publish both raw readings, the percentage change in elapsed replay time, the percentage change in peak RSS and the difference of nearest-rank per-block validation p99s. Divide each percentage change by its own control. Include the direct commitment timer, first block in each epoch, epoch 660, cumulative allocation, maximum live heap and total process time. Keep the slowest samples. Never infer synchronization overhead by dividing the commitment timer by total runtime.

A pair at or above a threshold is an observed miss. A pair below it is a point estimate. Two pairs cannot establish precision at these margins. Report both pairs even when they disagree. Blocks in one process share caches and garbage collection. They are not independent trials.

For a confirmatory study, fix a new sample size from independent pilot runs before collecting the evaluation set. Randomize and balance execution order within each host. Repeat on independently allocated hosts and representative operator hardware. Use the paired run as the unit of analysis. Report one-sided 95% upper confidence bounds by host class and workload. Require the upper bound for **every** primary measure to be strictly below its threshold. Treat inadequate precision as inconclusive.

Independently test a production-like signed-header build against an unmodified node and the instrumented control. Use separate producers and relays with measured delays and contention. Include real script workloads, full-size stake and UTxO state, block download, epoch crossings, restarts, invalid roots and competing chains. Measure header bytes, network traffic and database growth at matching snapshot epochs. The absence of a new database does not imply zero additional storage.

## Linux container trial

The original design specifies a dedicated 64 GiB machine. For the first Linux run we use one verified Vast.ai host in Japan with an Intel Core i7-12700. The offer allocates the entire GPU capacity of this machine. The experiment uses only the CPU. The Ubuntu 24.04 container has a 215 GiB writable filesystem and a 129,335,558,144 byte memory limit. The host has swap configured. The container has a swap limit of zero. The existing stop rule still applies to any host swap activity during a measured interval.

Run all six processes with `taskset -c 0,2,4,6,8,10,12,14` on this host. That selects one logical CPU per physical core. Check the topology with `lscpu -e=CPU,CORE,MAXMHZ` before choosing a mask on another machine. The analyser still uses one GHC capability. Capture the cgroup CPU and memory counters before and after the experiment. Leave the host frequency governor unchanged.

This is a separate pilot on a larger machine. CPU affinity limits where the processes run but does not exclude host activity on those cores. Shared host counters, frequency variation and container storage can all affect the result. This trial cannot establish performance on the originally specified machine. Keep the same input manifest, binary comparison, process order, thresholds and rejection conditions as the [original protocol](https://github.com/jtranq/cardano-consensus-commitments/blob/c12f55335414bb140e407d9e05333c18a5805f17/PILOT.md).

## Reproduce the pilot

Use the [native build prerequisites](REPRODUCE.md#build-and-acquire-the-fixture) and [Python dependencies](READINESS.md#reproduce-the-replay). Install GNU time and GNU coreutils. Run in a new directory under the research repository. The command below requires an absolute Unix timestamp in `REPLAY_STOP_AT`. Leave time for report generation, copying results and removing any rented server. The deadline stops replay processes only. It does not destroy a machine or stop provider billing.

```sh
set -eu
build="$PWD/.work/linux-build"
data="$PWD/.work/linux-input"
run="$PWD/.work/linux-run"
: "${REPLAY_STOP_AT:?Set the absolute replay cutoff in Unix seconds}"
bash scripts/build.sh "$build" cloud
python3 readiness/fixtures.py "$data"
python3 readiness/archive.py "$data" --keep-from 8844
python3 readiness/pilot.py "$build/db-analyser" "$data" "$run" --deadline "$REPLAY_STOP_AT"
```

Verify `results/pilot.json` has `verified` set to `true` before interpreting the comparison. That flag covers data checks and successful completion only. Retain the entire run directory privately, including raw samples, ledger timing files, pool exports and logs. Publish the machine description, checksums and sanitized reports. A second analyst can regenerate the paired report from the raw files with `python3 readiness/readiness_report.py "$data" "$run" "$run/recheck" --rounds 2`.

## Reviewing the timings

The [timing exporter](readiness/pilot_timings.py) joins the four raw logs on epoch, slot and transaction count. It keeps the ledger time in microseconds and the commitment timer in nanoseconds for each block. Compute validation time in nanoseconds as `1000 * ledgerUs + hookNs` before taking the percentile. The control includes the timer overhead. The elapsed replay and peak RSS measurements come from separate process counters.

Run `python3 readiness/pilot_timings.py "$run/results" --export-from "$run"` after a successful pilot. Run the same command without `--export-from` to check a published timing archive against the epoch and process reports. This checks the arithmetic and consistency of the published data. Verifying the commitments themselves requires the mainnet inputs and analyser output.
