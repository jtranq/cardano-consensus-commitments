# Three-host signed-header pilot

The [Linux replay](PILOT.md) used historical headers. A node that actually signs and checks the extra field also has to forge blocks, send them to peers and synchronize from other nodes. This pilot exercises those paths in a private Conway network.

See the [longer three-host trial](WAN-LONG.md) for the compact implementation on two real network routes.

## Results

**The pilot missed the proposed synchronization, latency and memory targets.** All five full runs converged. Python reproduced all 1,533 signed commitments from the two enabled runs. The control and stock nodes omitted the field. The database layout stayed the same.

We [published the procedure](https://github.com/jtranq/cardano-consensus-commitments/blob/ed83638/WAN.md) before measuring. Each run used the same 8,919 signed payments over four short epochs. Each of the three relay stores contained the same adopted chain within a run. An observer restarted from its partial database and synchronized twice from empty databases. All 15 attempts recovered the expected tip and stake.

| Run in execution order | Adopted blocks | Other blocks forged | Resume (s) | Cold starts (s) |
| --- | ---: | ---: | ---: | ---: |
| Control 0 | 829 | 270 | 7.65 | 10.04, 9.73 |
| Enabled 0 | 749 | 263 | 7.14 | 9.74, 10.41 |
| Enabled 1 | 784 | 219 | 6.53 | 9.97, 9.50 |
| Control 1 | 783 | 222 | 6.11 | 9.62, 10.04 |
| Stock 11.2.4 | 828 | 248 | 6.45 | 8.90, 9.23 |

### Synchronization and memory

We trimmed only empty tail blocks to compare 749 adopted blocks with every payment intact. All four sources replayed to their expected tips and stake roots. The observer in Quebec fetched each chain from Japan four times in alternating order. All [16 measurements](results/readiness/wan/matched.json) reached the expected tip and stake.

| Enabled versus control | Pair 0 | Pair 1 | Proposed limit |
| --- | ---: | ---: | ---: |
| Median cold sync | 9.315 to 9.639 s | 8.864 to 9.211 s | |
| Change in elapsed time | +3.48% | +3.91% | <1% |
| Change in median peak RSS | +1.64% | +3.87% | <2% |
| Change in maximum peak RSS | +8.49% | −2.26% | <2% |
| Change in median bytes exchanged | +0.54% | +0.52% | |

Median elapsed time increased by 324 and 347 ms. These are short samples on one route. Individual timings overlap. Block packing, leadership and network conditions vary even at equal height. These observations cannot isolate the time spent hashing or predict a mainnet sync penalty.

The largest increase in peak resident memory among live producers and relays was 3.08% in pair 0 and 1.26% in pair 1. The resumed observer rose 6.27% in pair 1. The separately built stock release used 281 to 299 MiB across the six live roles. The experimental binary with commitments disabled used 327 to 369 MiB. A stock build with the same dependencies and compiler flags would help explain that gap. The two paired comparisons use the same executable to isolate the rule change.

No extra database or proof index was required. Each signed field adds 34 bytes per block or 25,466 bytes to one copy of 749 headers. Total database sizes also include losing forks, snapshots and duplicate blocks across stores. The enabled relay stores occupied 30.17 to 31.62 MiB. This experiment excludes historical proof serving.

### Forging and validation

These are changes in p99 milliseconds on the same host. The proposed limit is less than 1 ms in each role. All 4,119 forge intervals in the paired trials were available. Of 18,870 possible adopted block and node combinations, 1,122 lacked a paired validation interval. We excluded missing observations. Batching can affect this sample.

| Pair | Site | Forging | Producer validation | Relay validation |
| --- | --- | ---: | ---: | ---: |
| 0 | Japan | +0.152 | +2.352 | +0.346 |
| 0 | Quebec | +1.997 | −4.099 | +8.691 |
| 0 | Italy | +6.236 | +11.692 | +2.907 |
| 1 | Japan | +2.149 | −1.188 | +0.340 |
| 1 | Quebec | +0.522 | +0.260 | +6.720 |
| 1 | Italy | +0.795 | +9.123 | −8.061 |

**The first local forge after an epoch transition is worth investigating.** In an exploratory breakdown, 9 of 18 such forges exceeded 1 ms with commitments enabled. None of the 18 controls did. The median was 1.551 ms versus 0.199 ms. This comparison excludes genesis. Looking only at subsequent forges in each epoch, the largest increase in p99 was 0.690 ms. The table above includes every forge.

The [stake cache](https://github.com/jtranq/ouroboros-consensus/blob/f0b2ba6905ef0bb30825745efe5f187d77b09e4a/ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Ledger/Commitment.hs#L36-L63) resets at epoch boundaries. A producer might already have processed a peer's block before its first local forge. Instrument cache misses and time the stake rebuild directly before changing when it runs. A separate follow-up should measure validation and synchronization over longer chains with a mainnet-sized ledger and script execution. These four accelerated epochs make boundary work unusually frequent.

### Network and recovery

The private network ran on three independent Ubuntu 24.04 hosts. We used direct SSH tunnels between hosts and bound Cardano ports to loopback. Japan used a Ryzen 9 7900, Quebec an i5-11400 and Italy an EPYC 7452. Each node used two GHC capabilities and a 2 GiB heap limit. Host swap counters did not change across the full runs. No container recorded an out-of-memory kill.

Across the paired trials the fastest probe round trips ranged from 108 to 240 ms. Estimated median time from forging to validation by a remote relay ranged from 329 to 758 ms across routes. Route p99 ranged from 0.596 to 3.381 s. These intervals include network transit, block retrieval and validation. Clocks and asymmetric routes limit their precision.

The initial 85-second rehearsal failed to converge. The relays shared 30 blocks before splitting. Japan and Quebec adopted 49 blocks with 707 payments. Italy adopted 37 with 222 payments. The relays logged `CandidateTooSparse`. With `k=32` the [forecast window](https://github.com/jtranq/ouroboros-consensus/blob/f0b2ba6905ef0bb30825745efe5f187d77b09e4a/ouroboros-consensus/src/ouroboros-consensus/Ouroboros/Consensus/MiniProtocol/ChainSync/Client.hs#L1822-L1858) can prevent comparison of competing chains. We retained the [rehearsal](results/readiness/wan/rehearsal.json.gz) separately. None of the five scheduled runs with `k=200` logged that exception. The pilot did not isolate the cause of the rehearsal split.

The [separate single-host checks](results/readiness/wan/scenarios.json) rejected both a missing root and a validly signed header containing an incorrect root before adoption. A snapshot restart advanced from height 35 to 47. A fork switch rolled back 17 blocks across an epoch boundary. In [three stake-changing forks](results/readiness/wan/divergence.json) the losing branches rolled back 73, 59 and 51 blocks. Each removed a 100 ADA payment and recovered the expected stake root after restart.

### Evidence and cost

The [summary](results/readiness/wan/summary.json) includes each role, site and route. The [site exports](results/readiness/wan/) contain signed headers, transaction IDs, pool weights, trace timestamps, resource measurements and synthetic payment bytes. The [event counts](results/readiness/wan/events.json) include fork switches and sparse candidate exceptions. The [host records](results/readiness/wan/hosts.json) include binary hashes and resource limits. The [package list](results/readiness/wan/packages.json.gz) records Cabal versions and dependencies.

Vast.ai reported **$2.184** for this pilot, including the build and rehearsal. Compute cost $1.842, disk cost $0.316 and transfers cost $0.026. All three instances were destroyed after export. Estimating ongoing operator costs requires representative hardware and sustained workloads.

## Design fixed before measurement

Use three independent Linux hosts in Asia, North America and Europe. Each site runs one signing pool and a relay. Site B also runs an observer. The producer and its local relay connect over loopback. Each relay dials the other two relays through private TCP tunnels. The observer fetches from A across the real network. Both directions of each outgoing relay connection pass through a 100 Mbit/s queue with a nominal 0.01 ms round trip added. Peers share a host within a site.

Run a short rehearsal before measuring. Then run the same optimized executable with the original ten-field header on the control network and the signed eleven-field header on the enabled network. The private network magic selects the rule. Run control then enabled in pair 0. Reverse the order in pair 1. Use fresh databases and the same disposable keys and demand for each run. Run the stock node separately as a compatibility and performance reference. Preserve incomplete runs as diagnostics and identify retries separately.

Assign the three largest of the 2,875 active pool weights from epoch 640 to signing pools. Use 75 ms slots, 4,000 slots per epoch, security parameter 200 and active slot coefficient 0.99. Stop signing after 1,125 seconds. Submit 8,919 signed transfers in 1,024 batches with demand sampled from [30 mainnet epochs](results/readiness/traffic.csv). Transfers form a chain of change outputs. After a fork the sender can reoffer the signed suffix from the current unspent output. Require the entire payment sequence in order on the adopted chain. This exercises real signatures, spending, competing forks and stake rotation. It omits the mainnet UTxO population and Plutus workload. The accelerated schedule deliberately puts pressure on propagation.

## Measurements

Measure the time from the mempool snapshot to the forged block for all observed forges including losing forks. For each producer and relay measure the time between the ledger database push and valid candidate events for each adopted block. Pair by hash. Report absent intervals separately. ChainDB can validate a batch without emitting a completion event for every intermediate block. Use nearest-rank p99 per role and per site. Record per-process peak RSS, CPU, allocation, database layout and snapshot epochs. Keep the change in stored header size separate from measured traffic.

Estimate cross-host propagation from the forge event to remote relay validation. Estimate clock offsets from the shortest of nine application round trips in each direction before and after the live run. Use the midpoint of the two offset estimates. Asymmetric routing and clock drift can bias one-way timing. Use only local clocks for the acceptance metrics.

Stop the observer after 38% of the live interval. At the frozen tip restart from its database, then synchronize twice from empty databases. Validate the final tip and active stake. These chains will vary in length. For a separate cold comparison take the shortest adopted chain length across the four paired runs and reconstruct each prefix from its exact signed block bytes. Require every prefix to retain all the same payments. Confirm every source recovers the expected tip and stake. Synchronize a new peer four times per prefix. Alternate the forward and reverse execution orders. Compare median elapsed times from the first connection data to validation of the target hash. Record median and maximum observer RSS. Even with matching counts the block contents, slot intervals and packing can vary.

Recompute transaction, stake and combined roots independently in Python. Check the adopted chain against all three relay stores and compare the change in active stake to first-epoch payments. Run separate invalid-header, restart and competing-fork tests on the same build. Record failed checks. The [proposed thresholds](READINESS.md) are strictly below 1% additional sync time, 1 ms additional forging and validation p99, and 2% additional memory with no additional persistent database. Report each pair and role. This pilot estimates variability and cannot establish these bounds for production hardware.

## Reproduction

On Linux install the Protocol Buffers compiler (`protobuf-compiler` on Ubuntu), Snappy and liburing development packages alongside the [native prerequisites](REPRODUCE.md#build-and-acquire-the-fixture). We used GHC 9.6.7, Cabal 3.12.1.0, protoc 3.21.12 and Python 3.12.3.

Use the [optimized private build](DEVNET.md#optimized-private-network-build), the same node binary on the three hosts and the [Python dependencies](READINESS.md#reproduce-the-replay). The stock reference is Cardano node 11.2.4. Use CLI 11.7.0.0. Choose a new fixture directory under a private parent. Generate one fixture with the following command from the repository root.

```sh
python3 readiness/wan.py prepare "$cli" results/readiness "$fixture"
```

Use one copy per site. Give each site the genesis files and only its own disposable signing material under `seed/pools-keys/pool1` at A, `pool2` at B and `pool3` at C. Only A needs the signed payments and transaction IDs. Keep private keys off public repositories.

Number A, B and C from zero. Each site listens on loopback ports 24100 plus its index for the relay and 24200 plus its index for the clock echo service. Forward the other two sites' corresponding ports over private tunnels to the same loopback ports locally. Also forward ports 24300 through 24303 from A to B for the matched sync. Keep the hosts' clocks synchronized. Launch one worker per site at least 30 seconds ahead of a common Unix start timestamp. Use a fresh directory per run and private paths short enough for Unix sockets.

```sh
python3 readiness/wan.py trial "$node" "$cli" "$fixture" "$runs/$label" "$site" "$mode" "$start"
```

Use lowercase site names. Run `0-off`, `0-on`, `1-on`, `1-off` with mode `off` or `on` as indicated. For the separate `stock` run use the stock binary with mode `stock`. Use `smoke-on` in mode `on` with `--quick` for the rehearsal. The worker produces `worker.json` and retains the local logs and database. Transfer the site exports to the analysis machine. Retain the four paired directories on the hosts until the matched comparison finishes.

Save each exported `worker.json` under `$exports/$label/$site/` on the analysis machine. Collect and verify the live runs before starting the matched synchronization step.

```sh
out=results/readiness/wan
python3 readiness/wan_report.py "$out" --pack "$exports" "$fixture" --output "$out/summary.json"
```

Copy `$exports/schedule.json` to A and B. On A run `python3 readiness/wan_sync.py sources "$node" "$cli" "$runs" schedule.json --seconds 1800`. After it reports four recovered tips, on B run `python3 readiness/wan_sync.py observer "$node" "$cli" "$runs" schedule.json`. The sources stop after 30 minutes with this setting or on creation of `$runs/sync.done` at A. Copy `$runs/matched.json` from B into the results directory. Regenerate the report with `python3 readiness/wan_report.py "$out" --output "$out/summary.json"`.

Run the [rejection and fork checks](READINESS.md#reproduce-the-private-network) with the same optimized build on one host. To verify the published checksums, run `(cd results/readiness/wan && shasum -a 256 -c SHA256SUMS)`.

Run `python3 readiness/wan_report.py results/readiness/wan` to check published data without hosting a network. This verifies the synthetic payment signatures and transaction IDs. It checks the header chain, roots against exported pool weights, observer endpoints and reported measurements. It does not independently verify KES signatures, execute the transactions or authenticate the test network.
