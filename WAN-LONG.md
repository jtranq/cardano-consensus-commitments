# Transaction and stake commitments across three Linux hosts

A fresh peer in the [single-host trial](SYNC-LINUX.md) took a median 0.76% longer to synchronize over the slower simulated link. Two runs of the disabled node differed by 0.995% on that link. Can we distinguish the cost of the commitments from ordinary variation on a real network? The [earlier live test](WAN.md) also found unusually slow blocks around epoch changes. We will repeat it with the compact implementation and twice as many slots.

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

For the separate 100-second rehearsal use `smoke-on`, mode `on` and append `--quick`. Save each `worker.json` in `$exports/$label/$site/`. Put a copy of the live `traffic.csv` in a fresh output directory `$live` beside `$cold`. Generate the reports and then recompute them without writing.

```sh
python3 readiness/wan_long_report.py "$cold" --live "$live" --pack "$exports" "$fixture" --write
python3 readiness/wan_long_report.py "$cold" --live "$live"
```
