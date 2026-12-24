# Three-host signed-header pilot

The [Linux replay](PILOT.md) used historical headers. A node that actually signs and checks the extra field also has to forge blocks, send them to peers and synchronize from other nodes. This pilot exercises those paths in a private Conway network.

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

Use the [optimized private build](DEVNET.md#optimized-private-network-build), the same node binary on the three hosts and the [Python dependencies](READINESS.md#reproduce-the-replay). The stock reference is Cardano node 11.2.4. Use CLI 11.7.0.0. In an empty private directory generate one fixture with the following command from the repository root.

```sh
python3 readiness/wan.py prepare "$cli" results/readiness "$fixture"
```

Use one copy per site. Give each site the genesis files and only its own disposable signing material under `seed/pools-keys/pool1` at A, `pool2` at B and `pool3` at C. Only A needs the signed payments and transaction IDs. Keep private keys off public repositories.

Number A, B and C from zero. Each site listens on loopback ports 24100 plus its index for the relay and 24200 plus its index for the clock echo service. Forward the other two sites' corresponding ports over private tunnels to the same loopback ports locally. Also forward ports 24300 through 24303 from A to B for the matched sync. Keep the hosts' clocks synchronized. Launch one worker per site at least 30 seconds ahead of a common Unix start timestamp. Use a fresh directory per run and private paths short enough for Unix sockets.

```sh
python3 readiness/wan.py trial "$node" "$cli" "$fixture" "$runs/$label" "$site" "$mode" "$start"
```

Use lowercase site names. Run `0-off`, `0-on`, `1-on`, `1-off` with mode `off` or `on` as indicated. For the separate `stock` run use the stock binary with mode `stock`. Add `--quick` only for a rehearsal. The worker produces `worker.json` and retains the local logs and database. Transfer the site exports to the analysis machine. Retain the four paired directories on the hosts until the matched comparison finishes.

Save each exported `worker.json` under `$exports/$label/$site/` on the analysis machine. Collect and verify the live runs before starting the matched synchronization step.

```sh
out=results/readiness/wan
python3 readiness/wan_report.py "$out" --pack "$exports" "$fixture" --output "$out/summary.json"
```

Copy `$exports/schedule.json` to A and B. On A run `python3 readiness/wan_sync.py sources "$node" "$cli" "$runs" schedule.json`. After it reports four recovered tips, on B run `python3 readiness/wan_sync.py observer "$node" "$cli" "$runs" schedule.json`. The sources stop after 20 minutes or on creation of `$runs/sync.done` at A. Copy `$runs/matched.json` from B into the results directory. Regenerate the report with `python3 readiness/wan_report.py "$out" --output "$out/summary.json"`.

Run `python3 readiness/wan_report.py results/readiness/wan` to check published data without hosting a network. This checks the header chain, roots against exported transaction IDs and pool weights, observer endpoints and reported measurements. It does not independently verify KES signatures, execute the transactions or authenticate the test network.
