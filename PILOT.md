# Linux replay pilot

**Both pairs met the three proposed thresholds for offline replay on this host.** Across 30 mainnet epochs the transaction and stake commitments added 5.04 seconds in one pair and 11.56 seconds in the other. Neither comparison measures network synchronization, forging or the cost of checking a new signed header.

## Results

On 24 December 2026 we ran four full validations of epochs 640 through 669 on one Linux host. Each pass processed 638,103 blocks and 5,570,192 transactions. Pair 0 ran the control first. Pair 1 ran the optimized implementation first. The table keeps control on the left in both cases.

| Measure | Pair 0 control | Enabled | Change | Pair 1 control | Enabled | Change |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Replay time (s) | 2,549.473 | 2,554.509 | +0.198% | 2,547.573 | 2,559.133 | +0.454% |
| Validation p99 (ms) | 22.467 | 22.626 | +0.159 ms | 22.523 | 22.680 | +0.157 ms |
| Peak RSS (GB) | 16.685 | 16.811 | +0.76% | 17.222 | 16.491 | −4.25% |
| Whole process (s) | 2,580.28 | 2,585.32 | +0.20% | 2,578.47 | 2,590.00 | +0.45% |
| Maximum live heap (GB) | 15.943 | 15.601 | −2.14% | 16.357 | 15.593 | −4.67% |
| Cumulative allocation (TB) | 7.4153 | 7.4275 | +0.165% | 7.4153 | 7.4275 | +0.165% |

The [paired report](results/readiness/linux/summary.json) uses unrounded readings. Memory and allocation use decimal units. The two control RSS readings differed by 0.54 GB. That variation is larger than the 2% margin. The second pair gives little reason to expect a memory saving.

All 30 epoch digests matched the earlier replay in both enabled runs. The independent Python implementation checked each transaction tree, stake root and combined root. The four pool exports were identical to one another and to the original Mac exports. The initial stake weights matched the checkpoint and all 80,486 positive pool entries matched the external reference. Repeating the checks on the Mac with its separately downloaded inputs reproduced the four epoch reports and the paired summary byte for byte.

## Slow blocks and epoch boundaries

| Direct commitment timer | Pair 0 enabled | Pair 1 enabled |
| --- | ---: | ---: |
| Total (s) | 20.77 | 20.99 |
| Median per block (ms) | 0.0242 | 0.0245 |
| p99 per block (ms) | 0.216 | 0.218 |
| Median on the first block of each epoch (ms) | 2.422 | 2.445 |
| Maximum on the first block of each epoch (ms) | 3.912 | 3.875 |
| Blocks taking at least 1 ms | 565 | 564 |
| Longest observation (ms) | 35.463 | 5.134 |

The analyser builds the stake tree on the first block of each epoch. All 30 first blocks took more than 2 ms inside the commitment timer in both runs. These events are too rare to determine the pooled p99. The longest observation occurred at slot `201657624` in epoch 664. The same block took 0.050 ms in the second enabled run. These measurements cannot identify the cause of the outlier.

Epoch 660 contained 1,780,896 transactions. Its direct commitment p99 was 0.356 ms and 0.358 ms. Validation p99 rose from 32.748 to 32.960 ms in pair 0 and from 32.757 to 33.104 ms in pair 1. The largest increase in any single epoch occurred in epoch 650 in both pairs, at 0.485 and 0.431 ms.

The commitment timer covers computing the roots and updating the stake cache. The elapsed replay clock also includes ledger work, garbage collection and trace output. Variation in the rest of the run can offset the time spent computing the roots. The two clocks answer different questions.

## Limits and evidence

The [earlier Mac comparison](READINESS.md#mainnet-results) suffered memory pressure. On Linux we changed the machine, operating system and transaction root implementation together. We cannot attribute the difference between studies to any one change. Two pairs on a single container do not establish an upper bound on production overhead. The [live network tests](READINESS.md) still have open performance issues. This run used the in-memory ledger backend and cannot establish persistent storage costs.

The [host and process counters](results/readiness/linux/pilot.json) show zero swap traffic and zero CPU steal ticks in all four passes. Host major faults were 11, 1, 0 and 4 in execution order. The container recorded no CPU throttling or memory limit events between the [initial](results/readiness/linux/cgroup-before.txt) and [final](results/readiness/linux/cgroup-after.txt) readings. The Vast.ai charge was approximately US$0.43 including storage and transfer over about 3.4 hours. This is a single rental price.

The [results directory](results/readiness/linux) includes per-epoch reports, a [compressed timing record for every block](results/readiness/linux/timings.csv.gz), [toolchain versions](results/readiness/linux/toolchain.txt), [Cabal package versions and flags](results/readiness/linux/packages.csv), [raw file hashes](results/readiness/linux/raw.sha256) and [published file hashes](results/readiness/linux/SHA256SUMS). The package list is drawn from the final Cabal plan. The full plan and original analyser files were retained privately.

## Original question and comparison

The [original protocol](https://github.com/jtranq/cardano-consensus-commitments/blob/c12f55335414bb140e407d9e05333c18a5805f17/PILOT.md) asks whether the root-only implementation adds less than 1% to full replay time on a dedicated 64 GiB Linux machine. The other two thresholds are less than 1 ms additional validation p99 and less than 2% additional peak RSS. We [recorded the change of host](https://github.com/jtranq/cardano-consensus-commitments/commit/e0ec299) before timing began. A separate signed-header test must establish the costs of forging, download and validation of the extra field.

Build the [analyser](https://github.com/jtranq/ouroboros-consensus/commit/d8de23fc89876306626142939ebb77d56ca8e942) once against the [optimized library](https://github.com/jtranq/cardano-ledger/commit/a8b7fab0d7562ef4df1800e7222a1d5aa86bd1ee). Each fresh process opens the same checkpoint at the end of epoch 639. It fully validates the next 638,103 blocks through the end of epoch 669. The [input manifest](readiness/inputs.sha256) pins the compressed archives and configuration. Source data and independent checks are described in the [mainnet report](READINESS.md#what-the-mainnet-replay-measures).

The control performs the same ledger work and writes equal-width diagnostic samples with zero digests. The candidate computes the transaction root without constructing a proof trie. It builds the stake tree on the first block of each epoch. Both use the same executable and runtime settings. The time spent loading the checkpoint is excluded from the primary clock and included in the secondary process clock.

## Procedure fixed before measurement

The original target was a fresh Linux server with 8 dedicated vCPUs, 64 GiB RAM and 200 GiB local disk. See the [container trial](#linux-container-trial) for the actual allocation. Record the instance class and region. Save the toolchain versions and Cabal build plan with the run. Keep other workloads off the machine. Check for memory limits and leave swap disabled. The pilot records the binary and input manifest hashes, architecture, CPU model, available CPU count, kernel, memory and host counters. Use the same GHC runtime options as the earlier replay, including one capability. The extra cores primarily help with compilation.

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

The original design specifies a dedicated 64 GiB machine. For the first Linux run we use one verified Vast.ai host in Japan with an Intel Core i7-12700. The offer allocates the entire GPU capacity of this machine. The experiment uses only the CPU. The Ubuntu 24.04 container has a 215 GiB writable filesystem and a memory limit of 129,335,558,144 bytes. The host has swap configured. The container has a swap limit of zero. The existing stop rule still applies to any host swap activity during a measured interval.

Run all six processes with `taskset -c 0,2,4,6,8,10,12,14` on this host. That selects one logical CPU per physical core. Check the topology with `lscpu -e=CPU,CORE,MAXMHZ` before choosing a mask on another machine. The analyser still uses one GHC capability. Capture the cgroup CPU and memory counters before and after the experiment. Leave the host frequency governor unchanged.

The container had more memory than the original target. CPU affinity limits where the processes run but does not exclude host activity on those cores. Shared host counters, frequency variation and container storage can all affect the result. This trial cannot establish performance on the originally specified machine. The input manifest, binary comparison, process order, thresholds and rejection conditions were unchanged.

## Reproduce the pilot

From the research repository root, use the [native build prerequisites](REPRODUCE.md#build-and-acquire-the-fixture) and [Python dependencies](READINESS.md#reproduce-the-replay). Install GNU time and GNU coreutils. On Ubuntu 24.04 install `liburing-dev` for the Linux build. The in-memory run does not use the LSM backend. This trial built the pinned Cardano fork of libsodium 1.0.18 directly. Its `libsodium.pc` was first on `PKG_CONFIG_PATH`. Leave `VRF_ARCHIVE` unset with this layout. Use fresh build, input and output directories. The command below requires an absolute Unix timestamp in `REPLAY_STOP_AT`. Leave time for report generation, copying results and removing any rented server. The deadline stops replay processes only. It does not destroy a machine or stop provider billing.

```sh
set -eu
build="$PWD/.work/linux-build"
data="$PWD/.work/linux-input"
run="$PWD/.work/linux-run"
: "${REPLAY_STOP_AT:?Set the absolute replay cutoff in Unix seconds}"
JOBS=12 bash scripts/build.sh "$build" cloud
python3 readiness/fixtures.py "$data"
python3 readiness/archive.py "$data" --keep-from 8844
taskset -c 0,2,4,6,8,10,12,14 python3 readiness/pilot.py "$build/db-analyser" "$data" "$run" --deadline "$REPLAY_STOP_AT"
```

Verify `results/pilot.json` has `verified` set to `true` before interpreting the comparison. That flag covers data checks and successful completion only. Retain the entire run directory privately, including raw samples, ledger timing files, pool exports and logs. Publish the machine description, checksums and sanitized reports. A second analyst can regenerate the paired report from the raw files with `python3 readiness/readiness_report.py "$data" "$run" "$run/recheck" --rounds 2`.

## Reviewing the timings

To recheck the published data after installing the Python dependencies, run these commands from the repository root.

```sh
(cd results/readiness/linux && sha256sum --check SHA256SUMS)
python3 readiness/pilot_timings.py results/readiness/linux
```

The [timing exporter](readiness/pilot_timings.py) joins the four sets of analyser outputs on epoch, slot and transaction count. It keeps the ledger time in microseconds and the commitment timer in nanoseconds for each block. Compute validation time in nanoseconds as `1000 * ledgerUs + hookNs` before taking the percentile. The control includes the timer overhead. The elapsed replay and peak RSS measurements come from separate process counters.

Run `python3 readiness/pilot_timings.py "$run/results" --export-from "$run"` after a successful pilot. Run the same command without `--export-from` to check a published timing archive against the epoch and process reports. This checks the arithmetic and consistency of the published data. Verifying the commitments themselves requires the mainnet inputs and analyser output.
