# Where to measure node latency

The [CIP](https://github.com/jtranq/CIPs/blob/c94cc2cb3f04ece726448f1cd6c7baefdd6e8dcc/CIP-consensus-commitments/README.md#acceptance-criteria) sets limits on **added** p99 forging and validation latency. A measurement needs a precise start and stop, the same workload on upstream and v2, and independent pairs for the [statistical bounds](statistics.md). This diagnostic examines the first issue.

## Stock preflight

On 2 January 2027, two Linux 11.2.4 release nodes agreed on 1,033 blocks across four private epochs. The nodes started with 150,000 outputs and 2,875 pool registrations. The producer scheduled the first 1,024 [traffic rows](../results/readiness/traffic.csv), including 8,919 transfers and 2,230 Plutus V2 spends. Both nodes ran on the same shared host with 5 ms slots, two RTS capabilities each, a 1,536 MiB heap limit each, 14,000 slots per epoch and one epoch between scheduled snapshots. A direct loopback connection linked them. The [retained series](../results/qualification/clocks/pilot.cbor.zst) contains the summary and timestamps for every measured block.

| Machine log interval | Median, ms | p99, ms | Maximum, ms |
| --- | ---: | ---: | ---: |
| Mempool snapshot to forged block | 0.208 | 2.008 | 5.606 |
| Leader decision to forged block | 0.966 | 20.030 | 128.288 |
| Producer ledger push to valid candidate | 2.706 | 40.037 | 266.970 |
| Relay ledger push to valid candidate | 2.660 | 53.571 | 173.989 |

Both forging rows end at the same event for each block. The [pinned forge path](https://github.com/IntersectMBO/ouroboros-consensus/blob/88ae3dbc203891130b77247d9efd0f5606da1533/ouroboros-consensus-diffusion/src/ouroboros-consensus-diffusion/Ouroboros/Consensus/NodeKernel/Forge.hs#L103-L149) emits its mempool snapshot trace after ticking the ledger and selecting transactions. The later start omits both. Percentiles of different intervals cannot be subtracted to estimate the p99 of the omitted work.

The [ledger push trace](https://github.com/IntersectMBO/ouroboros-consensus/blob/88ae3dbc203891130b77247d9efd0f5606da1533/ouroboros-consensus/src/ouroboros-consensus/Ouroboros/Consensus/Storage/LedgerDB/Forker.hs#L382-L396) occurs per block. The [valid candidate trace](https://github.com/IntersectMBO/ouroboros-consensus/blob/88ae3dbc203891130b77247d9efd0f5606da1533/ouroboros-consensus/src/ouroboros-consensus/Ouroboros/Consensus/Storage/ChainDB/Impl/ChainSel.hs#L1304-L1352) occurs after validating a suffix and running the success continuation. It can cover multiple blocks and chain selection. This preflight accepted only single-block suffixes with uniquely matched starts and ends. UTC log timestamps can move with the wall clock. The preflight supplies no v2 observation.

## Diagnostic clock sites

The [optional overlay](../readiness/node-clock.patch) applies to both pinned Consensus trees. The [build script](../readiness/node-clock.sh) checks clean sources, preserves the original executables and plans, records the two modified source hashes and restores the overlays. It creates separate binaries named `clocked`. These are diagnostic tools. The [upstream patches](upstream.md) and release qualification set remain unchanged.

* After the leadership check, start a monotonic clock immediately before ticking the ledger. Take a second reading just before the call to forge the block. Stop after forcing its signed header hash. This includes selection, forker release and hashing. The second reading separates preparation from assembly. Forecasting the ledger view and determining leadership precede this interval.
* Start the validation clock after the push trace and immediately before `applyThenPush`. Stop when that invocation returns. This includes table reads, ticking, the extended ledger's header and body checks, and pushing the successful state. Resolution of a block reference is recorded separately from application by value. Earlier network header checks, the chain selection continuation, propagation and settlement are outside the measurement.
* Emit the block identity, path and readings in one RTS user event after the stop. Match by role, slot and full header hash. Require each measured header on both chains. Reject missing or repeated observations, failed validation, reapplication, ambiguous UTC intervals and reversed clocks. Measure the first 1,033 blocks with no warm-up exclusion. Keep epoch boundaries and slow blocks. Only the selected time and block fields from the logs leave the temporary network.

The [driver](../readiness/v2_clock.py) runs upstream, instrumented v2, instrumented upstream and v2 in that order. The isolated trials reuse one temporary test fixture to keep the initial funds and signed transactions identical. Each has a new start time and separate databases. Compare complete headers and commitment roots within each network. Compare package plans, payment order and initial funds across runs. Different start times can change slots, block packing and epoch membership. All binaries use the same RTS settings with event logging enabled.

Instrumentation can move evaluation and change scheduling or allocations. Validate each clock site with maintainers and quantify measurement bias before freezing the study design. One shared host cannot qualify production performance. No calibration observation enters the paired bounds.

## Four live networks

The [2 January 2027 run](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53289997930/job/165032047332) linked the original and diagnostic nodes against byte-identical Cabal plans within each arm. Only the commitment package differed in the normalized package lists across arms. The uninstrumented v2 executable SHA-256 was `63f72fd8d985b9715e25df1820f61bef9cbd94af2bb9b97d5e4dda6eee71ccfd`, the same as the [30-epoch replay](replay-evidence.md). All four binaries had different digests. The [receipts](../results/qualification/clocks/evidence.json) identify the original ZIP and the rebuilt report.

Each run used the stock preflight scale and settings. Each producer and relay agreed on every one of 1,033 measured blocks. Every run included the same 8,919 ordered transaction IDs, 2,230 Plutus V2 spends and a rejected wrong-answer control. Both signed networks matched the independently computed roots. The two diagnostic runs recorded 2,066 monotonic forge intervals and 4,132 individual applications across the producers and relays. All were applications by value. None required resolving a block from storage.

### Clock sensitivity

Nearest-rank p99 in milliseconds, using all 1,033 samples per column. Differences use the unrounded nanoseconds.

| Interval | Upstream | V2 | V2 minus upstream |
| --- | ---: | ---: | ---: |
| Original nodes, UTC snapshot to forged | 0.579 | 0.630 | +0.051 |
| Original nodes, UTC leader to forged | 16.429 | 16.167 | −0.262 |
| Original nodes, UTC relay push to valid | 38.899 | 40.994 | +2.095 |
| Diagnostic nodes, monotonic preparation | 16.387 | 19.679 | +3.293 |
| Diagnostic nodes, monotonic assembly through signed header hash | 0.480 | 0.581 | +0.102 |
| Diagnostic nodes, monotonic full forge interval | 16.869 | 20.199 | **+3.330** |
| Diagnostic nodes, monotonic producer application | 36.621 | 39.855 | +3.234 |
| Diagnostic nodes, monotonic relay application | 38.423 | 40.157 | **+1.733** |

The last three observed increases exceed 1 ms. The broader UTC interval on the original nodes and the monotonic interval on the diagnostic builds give opposite signs for the observed forging change. This comparison changes both the clock and the execution. It cannot isolate instrumentation overhead. On the same diagnostic v2 blocks the median difference between the full forge clock and the short UTC interval was 0.701 ms. The p99 of those differences was 19.608 ms.

| Per-process peak RSS, KiB | Upstream | V2 | Change |
| --- | ---: | ---: | ---: |
| Original producer | 423,448 | 454,500 | +7.333% |
| Original relay | 424,888 | 428,704 | +0.898% |
| Diagnostic producer | 428,720 | 478,684 | +11.654% |
| Diagnostic relay | 403,680 | 430,732 | +6.701% |

The original producer's observed growth exceeds 2%. The relay observation was smaller. These process maxima include startup and shutdown. Keep the roles separate. There was no timed synchronization workload. One observation per configuration gives no finite 95% upper sign bound. These are performance concerns to resolve before qualification. They cannot establish a pass or failure of the CIP's confidence limits.

### Which work dominates the slow blocks

The nearest-rank p99 of 1,033 blocks is the eleventh slowest. On **every one of the eleven slowest** monotonic forge intervals, preparation through selection and release of the forker accounted for at least 97.13% of elapsed time on upstream and 97.42% on v2. The measurements include scheduling pauses. The split cannot attribute all of that time to CPU work in the ledger.

There is a separate effect at epoch transitions. In the v2 diagnostic run, assembly through the signed header hash took 3.362, 3.110 and 3.664 ms on the first blocks of epochs one to three. On upstream it took 0.141 and 0.169 ms on the two corresponding transitions observed there. The original v2 UTC snapshot-to-forged intervals were 3.184, 3.096 and 3.116 ms. Transaction groups and leader slots differ. The [implementation](../devnet/v2/Commitment.hs) promotes the preceding forecast and computes the new forecast from the ticked mark snapshot. Isolate that calculation with matched ledger states before attributing the whole difference to hashing. Include activation, ordinary transitions and restoration separately in the next study. Preserve the current wire format and branch-local promotion rule.

### Identical transaction groups

The upstream diagnostic run included 805 nonempty blocks. The v2 diagnostic run included 813. Matching exact contiguous ranges in the shared transaction sequence left **506 groups containing 4,536 transactions**. This comparison excludes empty blocks and differently packed groups. It is exploratory and cannot replace the full sample.

| Diagnostic measure on matching groups | Upstream p99, ms | V2 p99, ms | Within-group increase at p50, ms |
| --- | ---: | ---: | ---: |
| Full forge interval | 15.147 | 22.140 | 0.037 |
| Assembly through signed header hash | 0.464 | 0.577 | 0.024 |
| Relay application | 37.940 | 40.113 | 0.069 |

The group p50s and run p99s answer different questions. These blocks share a process, history and queues. Equal transaction IDs do not imply the same slot, epoch, ledger history or garbage collection. The full ordered series and source hashes remain in the [summary](../results/qualification/clocks/summary.json) and [block records](../results/qualification/clocks/clocks.cbor.zst).

## Moving the reward threshold

In the four live runs, the three slowest UTC leader-to-forged intervals in each run occurred on the first blocks after offset 5,658 within their respective epochs. The two diagnostic binaries also ranked those blocks first through third by full monotonic forge time and by relay application time. We noticed the offsets after examining these runs.

The pinned Ledger [window calculation](https://github.com/IntersectMBO/cardano-ledger/blob/526942ec923cff341ade0560740e5f2834e582ee/eras/shelley/impl/src/Cardano/Ledger/Shelley/StabilityWindow.hs#L28-L35) uses `s = ceil(4k/f)`. The [reward update rule](https://github.com/IntersectMBO/cardano-ledger/blob/526942ec923cff341ade0560740e5f2834e582ee/eras/shelley/impl/src/Cardano/Ledger/Shelley/Rules/Rupd.hs#L101-L152) starts pulsing after offset `s`. On the first opportunity **strictly after** offset `2s`, it completes any remaining work. An already completed update needs no such catch-up. With the fixture's active slot coefficient of 0.99 and security parameter 700, these thresholds are 2,829 and 5,658. An offset exactly equal to 5,658 remains inside the pulsing window.

### Follow-up on unmodified release nodes

Before the follow-up we predicted that changing the private security parameter to 500 would shift the slow intervals to the first blocks after offset 4,042. The local control ran 500 first and 700 second on two unmodified Linux 11.2.4 nodes. Both arms shared the test keys, initial funds and transaction schedule. Epoch length and snapshot interval stayed at 14,000 slots. Start times, leader schedules and block packing differed. Both networks processed 8,919 transactions including 2,230 script spends in 1,033 blocks. The comparison uses the same producer's UTC leader-to-forged interval at two offsets within each epoch.

| Stock run | Epoch | First offset after force threshold | Elapsed, ms | Rank from slowest | Elapsed at first block after other threshold, ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| [k = 500](../results/qualification/clocks/stock-500.cbor.zst) | 0 | 4,075 | 53.721 | 3 | 2.055 |
| k = 500 | 1 | 4,067 | 59.052 | 2 | 0.779 |
| k = 500 | 2 | 4,060 | 69.674 | 1 | 1.506 |
| [k = 700](../results/qualification/clocks/stock-700.cbor.zst) | 0 | 5,659 | 61.146 | 4 | 0.936 |
| k = 700 | 1 | 5,670 | 64.995 | 3 | 1.192 |
| k = 700 | 2 | 5,675 | 83.776 | 2 | 0.758 |

Each chain also included part of epoch three, ending before either threshold. Those blocks still count in the rankings. The longest interval with k = 700 occurred at height 398, slot 17,578, in a ten-transaction block. The UTC leader-to-forged interval was 137.203 ms. Only 0.545 ms elapsed after the mempool snapshot. The relay application proxy was 4.014 ms. The cause of that producer pause is unresolved.

The long intervals followed the predicted change in reward timing on stock. Both builds share this source of variation. The records do not expose the internal pulser state, runtime pauses or device queues. Changing the security parameter can also affect storage and other ledger behavior. This follow-up used one host with other local activity and no independent allocations. It gives no basis to change Cardano's security parameter, exclude these blocks, or attribute the remaining v2 overhead to rewards.

## Reproduce

Install the repository Python dependencies. For the local pilot use absolute paths to the pinned Linux 11.2.4 node and CLI. Use new directories for each run.

```sh
python3 readiness/v2_clock.py --pilot
python3 readiness/v2_clock.py new-pilot --run-pilot "$NODE" "$CLI"
python3 -m unittest discover -s readiness -p test_qualification.py -k NodeClocks -v
gh workflow run candidate.yml --ref main -f clocks=true
```

The [candidate workflow](../.github/workflows/candidate.yml) builds both nodes on a single Ubuntu runner, applies the measurement overlay, runs the four networks, saves public observations and rechecks the downloaded ZIP by ID and digest. For manual runs, start with the existing [combined v2 build](combined.md) and the pinned upstream build from `bash devnet/build.sh "$STOCK" upstream`. Keep the complete checkout and original plan for each.

```sh
bash readiness/node-clock.sh "$V2" v2
bash readiness/node-clock.sh "$STOCK" upstream
python3 readiness/v2_clock.py new-clocks --run "$STOCK" "$V2" "$CLI"
python3 readiness/v2_clock.py new-clocks --recheck
```

### Inspect the retained records

The [clock analysis](../readiness/clock_analysis.py) derives results directly from the compact records. Use a new directory for the ZIP. The download uses GitHub CLI. The last archive command uses only the saved original ZIP and repository inputs. The workflow requested 14 days of retention. The compact records exclude raw chains and cannot independently reproduce signatures or the complete ledger.

```sh
python3 readiness/v2_clock.py
python3 readiness/clock_analysis.py > clocks-analysis.json
python3 readiness/clock_analysis.py --save-zips clock-archive
python3 readiness/clock_analysis.py --zips clock-archive
python3 readiness/clock_analysis.py --run-controls shifted "$NODE" "$CLI"
python3 readiness/clock_analysis.py --controls shifted
```

The series is a Zstandard-compressed CBOR map keyed by run name. Each row contains the slot, header hash, transaction count and seven UTC nanosecond timestamps. In order those timestamps are leader decision, mempool snapshot, forged block, local push, local success, relay push and relay success. The diagnostic rows append three monotonic nanosecond readings for the forge path, then a path label and two monotonic readings per node for application, producer first. Only subtract readings from the same clock. Each stock control contains the security parameter, summary and rows. The local pilot omits the parameter and uses 700.

### Proposed measurement clarification for review

Specify the measurement sites and event coverage alongside the CIP limits. Record preparation and assembly separately and include both in the primary forging interval. Record validation per block, label the source of the block and distinguish initial application from reapplication. State which earlier header checks, if any, belong in the latency interval. Keep the same measurement sites and role in both arms. Require a separate instrumentation-bias control and document incomplete intervals. Freeze the distribution of workload, starting epochs, slot gaps and script activity before evaluation.

Retain all observations in the primary paired p99. Report the first block of each epoch and each reward threshold crossing as additional diagnostics with their denominators. Three isolated spikes among 1,033 blocks can be invisible at p99. Comparing only the slowest blocks or removing the shared Ledger work would answer a different question. This recommendation leaves the wire format, consensus rules and performance limits unchanged.

The [native forecast experiment](forecast-cost.md) isolates the distribution computation inside the epoch-boundary path, using the same decoded map for each implementation.
