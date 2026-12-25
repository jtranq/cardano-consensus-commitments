# Synchronization over longer chains

In the [fixed schedule trial](SCHEDULE.md) two fresh peers running the same software differed by up to 10% in the time they took to sync the same 1,026 blocks. We tested whether a longer chain would reduce that variation enough to measure a 1% difference.

**Extending the chain to 8,194 blocks did not establish synchronization overhead below 1%.** On the shorter link the measured increase was 1.63%. On the longer link it was 0.62%. Comparing with the average of the two identical baselines changed those estimates to 0.30% and 1.40%. The result on each link depends on which control we use.

The [Linux repeat](SYNC-LINUX.md) used separate CPU cores and disabled swap. Both links had median increases below 1% with either choice of baseline. The longer link still showed substantial variation.

## Results

We published the [comparison method](https://github.com/jtranq/cardano-consensus-commitments/blob/9cf8898d658dc7b35b7e69b2f02c70e381b62b57/LONG-SYNC.md) before starting the peers. Each row below covers six rounds. For each round we divided the time difference by the first designated baseline's time. The primary result is the median of those percentages. The last column uses the mean baseline time within each round as a sensitivity check.

| Simulated round trip | Repeat baseline, median (range) | Both commitments, median (range) | Both commitments vs mean baseline |
| --- | ---: | ---: | ---: |
| 90.84 ms | +1.49% (−0.54% to +5.87%) | +1.63% (−1.52% to +2.37%) | +0.30% |
| 209.39 ms | +0.72% (−4.48% to +2.92%) | +0.62% (−0.09% to +3.85%) | +1.40% |

![Individual paired changes for the two links at each checkpoint](results/readiness/long-sync/paired.svg)

The dark ticks show medians. The dashed line marks the proposed limit. See the [36 peer measurements](results/readiness/long-sync/runs.json) and [paired comparisons](results/readiness/long-sync/summary.json).

On the 209.39 ms link the median absolute difference between the two identical baselines fell from 2.45% at 1,026 blocks to 1.02% at 4,098 blocks and 0.99% at 8,194 blocks. On the 90.84 ms link it rose from 0.29% to 0.68% and then 1.49%. Removing the first 1,026 blocks left median increases of 2.24% and 1.14% for the shorter and longer links respectively. The remaining variation cannot be explained by connection setup alone.

The traffic measurement was more consistent. Adding 34 bytes to each signed header grew the header sequence by 278,596 bytes. The proxy counted both directions over the lifetime of each connection. Median additional traffic was 559,454 bytes on the shorter link and 557,758 bytes on the longer one. Every paired increase fell between 0.69% and 0.71%. The proxy did not classify messages by protocol, so the byte counts alone cannot tell us how much each protocol contributed to elapsed time.

## Coverage and limitations

All 36 fresh peers reached the expected tip and active stake root. We recorded 294,984 candidate timestamps with no missing blocks. An independent Python implementation verified the payment signatures and reconstructed the body hashes of both chains. It also reproduced all 8,194 commitments using pool weights queried from the node at the end of each of the 25 private epochs. The signed bodies measured 65.06 MB against a sampled demand of 65.27 MB.

The first attempt to replay each epoch prefix used a single volatile file. A local query failed and the node timed out during shutdown. We repeated the audit with complete chunks in the immutable store. All prefixes passed before timing began. No timed peers were discarded.

This experiment ran on one Apple M5 with 16 GB of memory. The host recorded swap reads in all 36 peer runs and swap writes in five. Those counts cover the entire machine. The proxy sometimes delivered data late by up to 78.1 ms. These observations could affect the timings. They do not establish a cause. The chain used private Conway rules, accelerated slots and payment transactions. The [30-epoch mainnet replay](PILOT.md) used an earlier build.

The next measurement should repeat these controls on a dedicated Linux host with swap disabled and separate CPU cores for the two sources, the peer and the proxy. Record queue delays and node garbage collection against the block timestamps. A repeatable difference between identical baselines would warrant fixing the measurement setup before another multi-host trial.

## Design before timing

Use the compact stake cache and keep the [acceptance criteria](READINESS.md) unchanged. Draw 8,192 block demands from the same 30 consecutive mainnet epochs using the existing stratified sampler. Match their transaction counts with 71,511 synthetic signed payments. Approximate their body sizes with metadata. Bracket these batches with two empty blocks. The two chains must have the same body hashes, slots and payment sequence. Require matching active stake at the tip and check the signed commitments against an independent calculation.

Use a single machine. Hold the two frozen sources open after loading their respective chains from block files. Start one fresh peer at a time with an empty database. Allow no snapshot transfers. Use the same two simulated round trips of 90.84 and 209.39 ms with the same jitter and 100 Mbit/s cap. Run all six permutations of baseline, identical baseline and combined commitments on each link. Alternate which link runs first each round. Retain every completed measurement and report host swap activity.

Keep the original timing window from the first read on the link through the peer's valid candidate event for the final block. Compare each run with the baseline in its own round on its own link. Use the median of these six paired percentage changes as the primary estimate on each link. Report the full range and the repeated baseline by the same method. Also compare the combined run to the mean of the two controls in its round to check sensitivity to the choice of baseline.

Measure progress at 1,026 and 4,098 blocks within the same catch-up. Report elapsed time after the first 1,026 blocks separately to check the influence of startup. These checkpoints share a connection and a workload. They are correlated and cannot be counted as additional trials. Compare median absolute differences between the two baseline runs across distances. A small median alone cannot establish a sub-percent effect if baseline variability remains large.

This is a test of measurement precision. A shared host, simulated links and synthetic payments limit what it can establish about live network performance.

## Reproduction

Use the [private network prerequisites](WAN.md#reproduction). This trial uses the [validation synthesizer](https://github.com/jtranq/ouroboros-consensus/commit/13d4c632864fe207f94de1d3dc4bac398cf03837) and the [compact cache](https://github.com/jtranq/cardano-ledger/commit/ae4749768069cc88c9f10798fd8e04d6c91cdc58). The node uses the normal tracing configuration. The extra validation tracer runs only during offline block synthesis.

The verifier reads exported payments, headers, pool weights, relative validation timestamps and peer measurements. It checks payment signatures, rebuilds the four Conway body components from the original bytes and verifies the body hashes in each chain. It checks each commitment using the active weights reported by a node replaying the corresponding prefix. KES and ledger validation require the node. No signing keys are published.

```sh
out=results/readiness/long-sync
(cd "$out" && shasum -a 256 -c SHA256SUMS)
python3 readiness/long_sync_report.py "$out"
```

For a new run use an empty build directory and a short path for private node sockets. The build script prepares the pinned sources and synthesizer. Build the full node in the same project. On a Mac with a separate Cardano libsodium archive set `VRF_ARCHIVE` to its absolute path. Run the following commands in Bash.

```sh
set -eu
build="$PWD/.work/long-build"
bash devnet/build.sh "$build" validate-compact
(
  cd "$build"
  opts=(--enable-optimization=1 --disable-benchmarks --disable-documentation
        --disable-library-profiling --disable-executable-profiling)
  if [[ -n ${VRF_ARCHIVE:-} ]]
  then
    opts+=("--ghc-option=-optl$VRF_ARCHIVE")
  fi
  cabal build exe:cardano-node "${opts[@]}"
  cp "$(cabal list-bin exe:cardano-node "${opts[@]}")" honest
)
lab=$(mktemp -d /tmp/cc-long-XXXXXXXX)
mkdir "$lab/fixture"
cp results/readiness/weights.json "$lab/fixture/"
cp results/readiness/long-sync/traffic.csv "$lab/fixture/"
cp results/readiness/weights.json "$lab/"
python3 readiness/long_sync.py "$build/scheduled" "$build/honest" \
  "$(command -v cardano-cli)" "$lab/fixture" "$lab/work" "$lab/output"
python3 readiness/long_sync_report.py "$lab/output" --write
python3 readiness/long_sync_report.py "$lab/output"
```

To regenerate the demand sample from the [archived mainnet data](READINESS.md#reproduce-the-replay) use the following commands. New private credentials change the block hashes between experiments.

```sh
python3 readiness/traffic.py "$data" "$data/measure/0-on.pools" "$lab/sample" --blocks 8192
cmp "$lab/sample/traffic.csv" results/readiness/long-sync/traffic.csv
cmp "$lab/sample/weights.json" results/readiness/weights.json
```
