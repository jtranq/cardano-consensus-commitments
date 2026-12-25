# Transaction and stake commitments across three Linux hosts

A fresh peer in the [single-host trial](SYNC-LINUX.md) took a median 0.76% longer to synchronize over the slower simulated link. Two runs of the disabled node differed by 0.995% on that link. Can we distinguish the cost of the commitments from ordinary variation on a real network? The [earlier live test](WAN.md) also found unusually slow blocks around epoch changes. We will repeat it with the compact implementation and twice as many slots.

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
