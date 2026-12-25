# Transaction and stake commitments across three Linux hosts

A fresh peer in the [single-host trial](SYNC-LINUX.md) took a median 0.76% longer to synchronize over the slower simulated link. Two runs of the disabled node differed by 0.995% on that link. Can we distinguish the cost of the commitments from ordinary variation on a real network? The [earlier live test](WAN.md) also found unusually slow blocks around epoch changes. We repeated it with the compact implementation and twice as many slots.

## Fixed-chain results

**The Japan comparison missed the 1% synchronization target.** In the [specified comparison](https://github.com/jtranq/cardano-consensus-commitments/blob/f6c13f3/WAN-LONG.md) the median paired change was +5.76% in Japan and −0.03% in the UK. The median absolute gap between identical baselines exceeded 1% on both routes. This experiment cannot isolate how much of the difference came from the commitments.

The source in Virginia used a Ryzen 9 5900XT. Peers in the UK and Japan used a Ryzen 7 5800X and Ryzen 9 9950X3D respectively. The node and CLI hashes matched the previous Linux trial. Round trips below are medians of the fastest of nine probes before each completed attempt.

| Receiver | Round trip | Baseline gap | Enabled vs baseline | Range | Enabled vs mean of controls |
| --- | ---: | ---: | ---: | ---: | ---: |
| UK | 86.0 ms | 1.34% | −0.03% | −0.94% to +1.77% | +0.01% |
| Japan | 186.9 ms | 2.78% | +5.76% | −4.33% to +23.82% | +5.52% |

![All completed comparisons at each checkpoint](results/readiness/wan-long-sync/paired.svg)

One of the 36 scheduled peers required a retry. The first enabled attempt at index 17 in Japan did not report validation of the tip within the 240-second wait. Its temporary log was deleted on shutdown so the cause is unknown. We changed the failure handler to retain logs on any subsequent timeout. The retry at the same position completed in 61.85 seconds. The table and chart describe the 36 completions out of [37 attempts](results/readiness/wan-long-sync/attempts.json). Excluding the entire round with the timeout raises the Japan estimate to +9.43%. This sensitivity check was added after the timeout.

Five of twelve completed pairs exceeded 1%. In the slowest relative comparison in Japan the enabled peer took 84.6 seconds against 68.3 seconds for the control. Its process used about one additional CPU second. The two identical controls in another round took 79.3 and 67.8 seconds. The receiver, route and SSH transport can all affect the elapsed time. We did not instrument transport retransmissions.

### Peer costs

| Receiver | Traffic | CPU time | Time in garbage collection | Peak RSS | Largest peak RSS increase |
| --- | ---: | ---: | ---: | ---: | ---: |
| UK | +0.70% | −0.109 s | −0.153 s | −0.64% | +1.93% |
| Japan | +0.70% | +0.478 s | +0.075 s | −1.23% | +0.87% |

These are medians of paired changes except for the final column. Each header grew by 34 bytes. Both routes carried about 0.56 MB more application traffic over 8,194 blocks counting both directions. The proxy excludes SSH framing. All twelve completed comparisons stayed below the memory limit for receiving peers. The benchmark allocations had zero swap use and no CPU throttling. Host counters recorded 84 pages read from swap during 15 peer intervals and no pages written. The [summary](results/readiness/wan-long-sync/summary.json) also includes host activity between peers.

All 36 completed peers reproduced the source tip and active stake root. The [peer records](results/readiness/wan-long-sync/runs.json) have all 294,984 candidate timestamps in the accompanying compressed files. The independent checker reconstructed all 8,194 commitments and both chains' body hashes from 71,511 signed payments and 25 sets of pool weights.

## Live results

**Forging stayed within the proposed limit in the one completed planned pair. Validation and peak memory exceeded their limits on some nodes. The second planned pair failed the convergence check.** Both enabled networks converged. Python reproduced all 4,414 signed commitments on their adopted chains. No node needed an additional persistent database.

The [30-epoch mainnet replay](PILOT.md) measured an earlier implementation on historical blocks. This trial used the compact implementation on a private network. It exercised signing, block transfer, verification, competing forks and observer restarts. The two experiments together do not establish that the compact implementation meets the targets at mainnet scale.

### Convergence and recovery

Each run used all 17,865 signed payments and reached the eighth private epoch. The table gives the adopted chain length and time for the observer in the UK to recover from Virginia. The [results](results/readiness/wan-long/summary.json) keep the extra control separate.

| Run in execution order | Blocks | Final tips agreed | Resume (s) | Two cold starts (s) |
| --- | ---: | --- | ---: | ---: |
| Control 0 | 2,227 | Yes | 8.45 | 12.20, 12.07 |
| Enabled 0 | 2,180 | Yes | 8.41 | 13.31, 11.97 |
| Enabled 1 | 2,234 | Yes | 9.15 | 12.26, 13.11 |
| Control 1 | 2,281 | No | See diagnostic | See diagnostic |
| Additional control | 2,098 | Yes | 8.15 | 11.39, 11.85 |

In control 1 the three relays agreed through 2,280 blocks. Virginia and the UK then selected an empty block at slot 29,991. Japan selected an empty block at slot 29,998 with the same parent. All sites reported the same active stake. The observer recovered Virginia's tip three times. The verifier rejected the run because the final tips differed. We preserved [both headers and all site exports](results/readiness/wan-long/1-off-divergent.json.gz). No further blocks were forged to resolve the tie. This test does not show whether the next block would have resolved it.

We ran an extra control after this failure. Its comparison to enabled 1 is supplementary. The original second pair remains incomplete. We kept a short rehearsal separate. One monitoring connection timed out during enabled 0. The remote workers finished that run and we verified the transferred exports before starting enabled 1.

### Latency and memory

The table gives enabled minus control p99 in milliseconds by site. The proposed limit is strictly less than +1 ms for each role. The first three rows are the planned pair. The last three use the extra control.

| Comparison | Site | Forging | Producer validation | Relay validation |
| --- | --- | ---: | ---: | ---: |
| Pair 0 | Virginia | +0.209 | +3.398 | −1.643 |
| Pair 0 | UK | +0.867 | +0.688 | +21.303 |
| Pair 0 | Japan | +0.032 | −2.116 | −1.033 |
| Supplementary | Virginia | +0.057 | −0.055 | +0.408 |
| Supplementary | UK | −0.238 | −3.030 | +1.878 |
| Supplementary | Japan | +0.030 | +1.591 | −2.258 |

The UK relay's validation p99 rose from 46.163 to 67.466 ms in pair 0. Its median rose from 1.396 to 1.435 ms. The much smaller p99 difference in the supplementary comparison limits what we can attribute to the new field. Leadership, block packing and forks varied across runs. The four converged runs had 48,251 paired validation intervals. Another 4,183 of 52,434 possible intervals lacked a matching event and were excluded. Batching may affect this sample. The [validation follow-up](VALIDATION.md) examines branch switches and the timing of reward calculations.

All 12,240 forge intervals in the converged runs were present. Of the six initial local forges with commitments enabled, five took over 1 ms. The slowest took 6.90 ms. The first local forge in each subsequent private epoch took under 1 ms on all three enabled producers in both runs. The primary p99 includes initial forges and losing forks.

In pair 0 the largest increase in peak RSS among producers and relays was 0.89%. The two fresh UK observers rose from 332.9 to 359.4 MiB (+7.96%) and from 342.6 to 355.4 MiB (+3.74%). The resumed observer increased by 0.60%. No role exceeded +2% in the supplementary comparison. Live chains differed in height. The [fixed-chain experiment](#fixed-chain-results) remains the primary synchronization comparison.

### Network and storage

In the four converged networks the fastest round trip of each probe series ranged from 85 to 256 ms. The estimated median time between forging and a remote relay's validation ranged from 278 to 806 ms by route and run. Route p99 ranged from 0.54 to 1.78 seconds. These estimates include block retrieval and validation. Asymmetric routes and clock error limit their precision. We use only local intervals to evaluate the 1 ms target.

Relay databases occupied 27.01 to 27.56 MiB in the four converged runs. The database directories were unchanged. The additional 34 bytes per signed header still consume storage. Retaining a proof index would be a separate operator decision. These trials did not measure proof serving.

The [event counts](results/readiness/wan-long/events.json) and [build dependencies](results/readiness/wan-long/packages.json.gz) accompany the site records. The five full runs had no cgroup swap use or CPU throttling. Other processes on the UK and Japan hosts read pages from swap. Vast.ai reported $3.911 for this experiment including the build, rehearsal, failed provisioning attempt and extra control. Compute cost $3.610, disk $0.268 and transfers $0.033. All rentals were removed.

## Verify the published measurements

Install the [Python dependencies](READINESS.md#reproduce-the-replay) and run these commands from the repository root. The checker verifies the conflicting tips separately. A successful archive check means the observations agree with the report. It does not certify that all runs converged or met the performance limits.

```sh
cold=results/readiness/wan-long-sync
live=results/readiness/wan-long
(cd "$cold" && shasum -a 256 -c SHA256SUMS)
(cd "$live" && shasum -a 256 -c SHA256SUMS)
python3 readiness/wan_long_report.py "$cold" --live "$live"
```

## Design before timing

Keep the [proposed limits](READINESS.md) unchanged. Additional synchronization time must be below 1%. Additional p99 latency must be below 1 ms for both forging and validation. Additional memory must be below 2%. The design must require no new persistent database. A private trial cannot establish readiness on its own. The separate requirement for at least 30 consecutive mainnet epochs still applies.

Use three separate Linux hosts with swap disabled. Use one compact node binary for both private network identifiers. Match CLI and node hashes across hosts. Assign two distinct physical cores to each node. Reserve separate cores for the proxy threads and driver. Check CPU affinity and record swap and throttling counters. Host activity outside our allocation remains uncontrolled. Route traffic over private SSH tunnels with a 100 Mbit/s limit per proxied connection and direction. Record clock probes and round trips. Use local clocks for all acceptance measurements.

In setup the Japanese host read pages from swap outside the allocation. Report host-wide swap page deltas for each live run and for the entire cold series on each machine. Flag affected intervals and keep them in the results. Reject any swap use in a benchmark cgroup, any nonzero cgroup swap allowance and any increase in CPU throttling. The single-host analysis continues to require zero host activity as well.

### Cold synchronization

At A prepare two signed chains with the [Linux trial workload](SYNC-LINUX.md#reproduction). Use 8,194 blocks spanning 25 private epochs. Require the same slots, 71,511 signed payments and body hashes in both modes. Keep the two source nodes up. Run one fresh peer at a time at B or C. Use all six permutations of disabled, repeated disabled and enabled on each link. Alternate which site goes first each round. Keep all 36 observations. Require the expected tip and active stake root at every peer.

For each link use the median of six within-round percentage changes from the designated disabled run. Measure from the first proxy read to local validation of block 8,194. Report the full range, differences between the identical baselines and sensitivity to using their mean. Also report progress at 1,026 and 4,098 blocks, traffic, process CPU time, garbage collection and peak resident memory. Treat a result close to the noise level as inconclusive.

### Live forging and validation

Run three producer and relay pairs with an observer at B. Use the same 2,875 initial stake weights and 17,865 signed payments in 2,048 batches. Use 75 ms slots, a security parameter of 200 and 4,000 slots per epoch. Each run lasts 2,250 seconds and reaches the eighth private epoch. Use the order `0-off`, `0-on`, `1-on`, `1-off`. Keep any short rehearsal separate. Stop the observer after 38% of the interval. Require it to resume and to synchronize twice from empty stores. Compare all final tips and stake roots.

Report each pair by site and role. Include losing forks and the first local forge in each epoch in the primary forging p99. Measure from the mempool snapshot event to the forged block event. For validation pair the ledger push and valid candidate events by adopted block hash on each node. Count missing intervals separately. Report changes in p99 latency and peak resident memory. Describe propagation and chain switches separately. Live height and packing can vary with leadership. Use the fixed chains for the primary synchronization comparison.

Independently reconstruct the payment IDs, block body hashes, active stake roots and header commitments in Python. Check payment signatures and parent links. The nodes validate KES signatures and execute the ledger rules. The offline checker relies on exported pool weights. Synthetic payments exercise sampled mainnet transaction counts and sizes. They do not reproduce mainnet script execution, state size or topology.

## Reproduction

Use the [Linux prerequisites](SYNC-LINUX.md#reproduction) and [long-chain build](LONG-SYNC.md#reproduction) through the step that creates the fixture. The experiments use `validate-compact` and the same executable for both modes. See [devnet/build.sh](devnet/build.sh) for the source pins. Use matching copies of the executable, native libraries and CLI on three x86-64 hosts. Set `node` and `cli` to the executable paths. Use a private working directory `lab` on each host. Select eight CPU IDs on distinct physical cores in the Bash array `cpus`. We used `(1 2 3 4 9 10 11 13)` at A and `(0 1 2 3 4 5 6 7)` at B and C.

Use the [private relay and clock tunnels](WAN.md#reproduction) for all three hosts. Forward A's loopback ports `24300` and `24301` to the same local ports on both B and C. Keep signing keys private. Allow each tunnel to reach only its peer's loopback services.

### Fixed chains

On A use the fixture with the 8,192-row trace and the common weights. Run the following commands in order.

```sh
python3 readiness/wan_long.py prepare "$build/scheduled" "$node" "$cli" \
  "$lab/fixture" "$lab/srv" "$lab/cold"
python3 readiness/wan_long.py serve "$build/scheduled" "$node" "$cli" \
  "$lab/srv" "$lab/cold" --cpus "${cpus[@]}"
```

Once `$lab/srv/shared/ready.json` appears, copy only `$lab/srv/shared` to `$lab/shared` on B and C. List the receiver order from the repository root.

```sh
PYTHONPATH=readiness python3 -c 'from scheduled import sync_order
for i, item in enumerate(sync_order()):
    print(i, item)'
```

For indices 0 through 35 run the following command once per index. Use B for `near` and C for `far`. Wait for each command to finish before starting the next.

```sh
python3 readiness/wan_long.py receive "$node" "$cli" \
  "$lab/shared" "$lab/cold" "$index" --cpus "${cpus[@]}"
```

Keep an ordered [attempt log](results/readiness/wan-long-sync/attempts.json) with the UTC launch time for every invocation. Match the index, trial, role and mode to the printed order. For successful peers copy `elapsedUs` from the result and set `outcome` to `complete`. For a tip timeout record `timeoutSeconds` of 240 and `outcome` of `timeout`. Record any retry separately at the same index. Save the log as `attempts.json` alongside the other exports.

On A run `touch "$lab/srv/done"` and wait for the sources to stop. Merge the three `cold` directories into a fresh directory `cold` on the analysis machine. Place a copy of [weights.json](results/readiness/weights.json) in its parent. Build the ordered run list and verify the results.

```sh
PYTHONPATH=readiness python3 - "$cold" <<'PY'
import sys
from pathlib import Path
from scheduled import read, write, sync_order
p = Path(sys.argv[1])
write(p / "runs.json", [read(p / f"{i}-{r}-{m}.json") for i, r, m in sync_order()])
PY
python3 readiness/wan_long_report.py "$cold" --write
```

### Live network

On the analysis machine make a separate `demand` directory with the same `weights.json` and the 2,048-row [live trace](results/readiness/wan-long/traffic.csv). Use `python3 readiness/wan.py prepare "$cli" "$demand" "$fixture" --extended`. Distribute the fixture as in the [original pilot](WAN.md#reproduction). Use a new working directory per run and the same Unix start time on all hosts within a run. Launch each site at least 30 seconds before that time. Use lower case site names and the order above.

```sh
python3 readiness/wan.py trial "$node" "$cli" "$fixture" "$runs/$label" \
  "$site" "$mode" "$start" --extended --cpus "${cpus[@]}"
```

For the separate 100-second rehearsal use `smoke-on`, mode `on` and append `--quick`. Save each `worker.json` in `$exports/$label/$site/`. Put a copy of the live `traffic.csv` in a fresh output directory `$live` beside `$cold`. For a converged series, generate the reports and then recompute them without writing.

To preserve a final-block split like the one observed in `1-off`, run `python3 readiness/wan_long.py export-tip "$runs/1-off" end.json` on each site before discarding its database. Put each `end.json` beside the corresponding `worker.json`. Keep all the original exports. Use a separate label `retry-off` for the additional control. The checker requires the two different empty tips to extend the same parent and verifies both branches. It only includes the first planned pair in `pairs`.

```sh
python3 readiness/wan_long_report.py "$cold" --live "$live" --pack "$exports" "$fixture" --write
python3 readiness/wan_long_report.py "$cold" --live "$live"
```
