# Validation latency during competing forks

The UK relay took 46.163 ms at p99 in the first [distributed control](WAN-LONG.md). The corresponding enabled run took 67.466 ms. The interval starts when ChainDB pushes a block and ends when it reports a valid candidate. It includes ledger work and changes to the selected chain. A slow observation alone cannot tell us how much of that time went into checking commitments.

**The delay persisted on blocks with no apparent branch switch.** When we restrict both runs to apparent chain extensions away from the reward deadline, the UK relay still took 19.290 ms longer at p99 with commitments enabled. The original limit applies to the change in p99 over the full sample. These subsets help locate the delays and do not change the result.

## Rechecking the distributed runs

| UK relay in the planned pair | Control p99 | Enabled p99 | Difference |
| --- | ---: | ---: | ---: |
| All measured intervals | 46.163 ms | 67.466 ms | +21.303 ms |
| Excluding the first block after each reward deadline | 34.318 ms | 56.788 ms | +22.470 ms |
| Also excluding inferred branch switches | 29.339 ms | 48.629 ms | +19.290 ms |

We reproduced all 24 sets of validation statistics from the four converged [three-host runs](WAN-LONG.md#live-results). They include the supplementary control. The divergent control remains separate. We could match 48,251 intervals and lacked a matching endpoint for 4,183 others.

The previous valid tip suggested a switch in 7,382 of the measured intervals (15.3%). We saw a similar proportion among the slowest intervals on each node (83 of 495 or 16.8%). All 170 measured first blocks past the reward deadline were in that tail. Another 22 had no matching endpoint. Of the 495 slow intervals, 34 met both conditions and 276 met neither.

The deadline is a useful place to look for expensive ledger work in this accelerated testnet. We identified that pattern while inspecting these same records. We cannot tell from these logs how much reward work was left or whether garbage collection coincided with it.

## Six nodes on one host

All three relays agreed on the final tip and stake root in each run. The independent checker reproduced all 1,753 commitments in the two enabled chains. Each network included the same 8,919 signed payments. Their placement in blocks varied.

| Execution order | Blocks | Range of validation p99 across nodes | Highest p99 inside commitment markers | Host swap pages read |
| --- | ---: | ---: | ---: | ---: |
| Control 0 | 896 | 25.363 to 31.511 ms | Disabled | 6,173 |
| Enabled 0 | 874 | 28.745 to 39.221 ms | 0.802 ms | 5,279 |
| Enabled 1 | 879 | 26.954 to 35.522 ms | 0.266 ms | 2,563 |
| Control 1 | 842 | 29.834 to 55.517 ms | Disabled | 2,045 |

Five of six nodes exceeded the proposed 1 ms increase in the first pair. In the second pair five of six were faster with commitments and one was 0.902 ms slower. The two controls differed substantially. The host read 16 KiB pages from swap in every run and wrote none. Those counters cover the entire machine. The table reports time inside the final block's commitment markers separately because it cannot establish the total cost of enabling commitments.

### Which blocks were slow?

We matched 20,633 intervals on the adopted chains. In all of them the previous-tip inference agreed with the explicit selection history. A switch occurred in 1,880 measured intervals (9.1%) and 19 of the 216 slow intervals (8.8%). Of 94 measured blocks just past the reward deadline, 92 were in that tail. These observations support the pattern seen in the distributed trial.

We compared identical blocks on nodes that switched branches and nodes that extended their chain. The median extra time for the final block ranged from 0.090 to 0.112 ms for producers and 0.130 to 0.176 ms for relays across the four local runs. Some individual differences exceeded 20 ms. In the distributed runs the medians ranged from −0.102 to +0.024 ms across both roles. This comparison cannot capture the time required to push earlier blocks on a competing branch.

The distinction matters for 425 local measurements that ended a candidate containing multiple blocks. In enabled run 1 the largest per-node p99 for those candidates was 63.532 ms measured from the first push. The largest p99 measured from the last push was 10.167 ms. These small groups have fewer than 100 observations per node so p99 is their maximum. The [summary](results/readiness/fork-latency/summary.json) preserves both measurements. Another 313 adopted block observations lack an interval. We found a push without a matching tip event for 307 of them. Six had no push on a producer before shutdown.

### Collection pauses and measurement limits

Of the 108 slow intervals with commitments enabled, two spent at least 1 ms inside the commitment markers. In one case the markers covered 1.025 ms of a 31.626 ms interval. In the other they covered 24.485 ms of 26.954 ms. Garbage collection overlapped 0.727 and 24.052 ms respectively.

In the full interval from the final push to a valid candidate, 101 of 108 slow enabled observations overlapped at least 1 ms of collection. In 37 it covered more than half the elapsed time. The corresponding counts for control 0 were 47 and 20 of 54. The association was present with the feature disabled too.

**Control 1 failed the clock alignment check.** Starting at slot 10,642 all six processes showed a discrepancy of about 116 ms between the node timestamps and the runtime event clock. We retained the raw timing series and made no adjustment. We withheld every comparison between those clocks for that run. Its node timings remain in the table and the clock change limits their interpretation.

Using only the runtime clock we can also examine the narrower span from the beginning of ledger application through the last validation marker. In that span 38 of 108 slow enabled intervals and 33 of 108 slow control intervals overlapped at least 1 ms of collection. The enabled span includes commitment work. This comparison cannot establish what caused the pauses on the distributed network.

### Next experiment

Repeat the same sequence of blocks and competing branches on an isolated Linux host with swap disabled. Measure allocations and collection pauses alongside ledger application, reward completion and chain selection using a single monotonic clock. Include repeated controls. Use the original uninstrumented comparison for acceptance. The [readiness criteria](READINESS.md) remain unchanged.

## Diagnostic design

We published the [local trial plan](https://github.com/jtranq/cardano-consensus-commitments/blob/97244a6/VALIDATION.md) before the four timed runs.

The original exports kept the first push and candidate timestamp by hash. They retained switch counts but did not identify each switch. On inspection the largest intervals recur just beyond slot 1,618 within each private epoch. The [ledger rule](https://github.com/jtranq/cardano-ledger/blob/4d36cc26f1bd9542db73623119b2f80476ee0d35/eras/shelley/impl/src/Cardano/Ledger/Shelley/Rules/Rupd.hs#L101-L151) requires an unfinished reward calculation to complete after twice the [randomness stabilisation window](https://github.com/jtranq/cardano-ledger/blob/4d36cc26f1bd9542db73623119b2f80476ee0d35/eras/shelley/impl/src/Cardano/Ledger/Shelley/StabilityWindow.hs#L28-L35). For the private parameters that is twice the ceiling of 800 divided by 0.99. The first adopted block strictly after this point is a timing marker. The reward calculation could have finished earlier.

We classified an observation on the final chain as a likely switch if the previous valid tip was outside that chain. This inference depends on the recorded sequence of valid tips. The original exports do not let us check it directly.

For the local diagnostic we ran three pairs of producers and relays on a 16 GiB Apple M5 with macOS 26.4. We used one traced compact executable in both modes. Each process ran with `-N2 -M768m -T -s -l-agu`. We started a fresh private network for each run and reused the [1,024-batch trace](results/readiness/traffic.csv) and [2,875 pool weights](results/readiness/weights.json).

Each run had 15,000 slots of 25 ms and reached four private epochs. We retained 4,000 slots per epoch, a security parameter of 200 and an active slot coefficient of 0.99. We configured relay links for 100 Mbit/s with round trips of 30, 62 and 82 ms to approximate the distributed delays in slots. We excluded the startup rehearsals. The faster clock, tracing, common host and simulated links limit comparisons with the distributed runs.

## Reading the measurements

Each producer and relay has its own p99 for each run. We take the observation at rank `ceil(0.99 × count)` after sorting from fastest to slowest. We call all intervals at or above that value the tail. We count how often an event occurs there and how often it occurs across all observations. Multiple nodes observe the same block. These counts are descriptive and the observations are correlated.

One [candidate](https://github.com/jtranq/ouroboros-consensus/blob/13d4c632864fe207f94de1d3dc4bac398cf03837/ouroboros-consensus/src/ouroboros-consensus/Ouroboros/Consensus/Storage/ChainDB/Impl/ChainSel.hs#L1304-L1352) can contain several blocks. Only the tip gets a `ValidCandidate` timestamp. We retain the published definition of validation time from the first push of that hash to the first matching `ValidCandidate`. This includes [chain selection](https://github.com/jtranq/ouroboros-consensus/blob/13d4c632864fe207f94de1d3dc4bac398cf03837/ouroboros-consensus/src/ouroboros-consensus/Ouroboros/Consensus/Storage/ChainDB/Impl/ChainSel.hs#L903-L979). We leave missing endpoints out. In the new runs we also measure from the first push of the entire candidate to that same end event. Both intervals exclude work before the first push they measure.

In the local runs we replay each node's selection history from the parent links of forged blocks. We check that a rollback to a common ancestor agrees with an explicit `SwitchedToAFork` event. For the same-block comparison we require a measurement on all three producers or all three relays. For each hash with both paths we subtract the median for nodes that extended their chain from the median for nodes that switched. Hardware, arrival order and prior work can still differ.

We align GHC events to the node clock using the runtime's wall clock record. We match each set of validation markers to a push by slot and order. If a span falls outside its push interval by more than one microsecond we withhold every overlap that needs both clocks for that process. We sum disjoint spans for the transaction trie, stake cache hit or rebuild, combined root and preparation of the next stake root. These times include any pauses within those markers. We merge overlapping collection windows across runtime threads before measuring overlap. Memory allocated while building a commitment can trigger collection later. The markers cannot measure this indirect cost.

## Reproduction

Use the [Python dependencies](READINESS.md#reproduce-the-replay) and run the following from the repository root. The [export](results/readiness/fork-latency) includes the signed payments, adopted headers, stake inputs, selection events and runtime intervals. The report also reads the [prior distributed measurements](results/readiness/wan-long). The Python checker verifies payment signatures, body hashes and commitments. It uses the exported stake snapshots. The nodes perform KES and ledger validation.

```sh
out=results/readiness/fork-latency
(cd "$out" && shasum -a 256 -c SHA256SUMS)
python3 readiness/fork_report.py "$out"
```

To collect new evidence use the [build prerequisites](WAN.md#reproduction) and a fresh directory. Use Bash with GHC 9.6.7 and `cardano-cli` 11.7.0.0. Set `VRF_ARCHIVE` if the [pinned compact build](LONG-SYNC.md#reproduction) needs a separate libsodium archive.

```sh
set -eu
umask 077
build="$PWD/.work/fork-build"
bash devnet/build.sh "$build" validate-compact
(
  cd "$build"
  printf '\npackage ouroboros-consensus\n  flags: +commitment-trace\n' >> cabal.project
  opts=(--enable-optimization=1 --disable-benchmarks --disable-documentation
        --disable-library-profiling --disable-executable-profiling)
  if [[ -n ${VRF_ARCHIVE:-} ]]
  then
    opts+=("--ghc-option=-optl$VRF_ARCHIVE")
  fi
  cabal build exe:cardano-node "${opts[@]}"
  cp "$(cabal list-bin exe:cardano-node "${opts[@]}")" traced
)
lab=$(mktemp -d /tmp/cc-fork-XXXXXXXX)
cli=$(command -v cardano-cli)
python3 readiness/wan.py prepare "$cli" results/readiness "$lab/fixture"
trial=("$build/traced" "$cli" "$lab/fixture" "$lab/work")
python3 readiness/fork_trial.py "${trial[@]}" --quick
python3 readiness/fork_trial.py "${trial[@]}"
cp results/readiness/weights.json "$lab/"
ln -s "$PWD/results/readiness/wan-long" "$lab/wan-long"
python3 readiness/fork_report.py "$lab/output" --pack "$lab/work" "$lab/fixture" --write
python3 readiness/fork_report.py "$lab/output"
```

Keep the fixture and working directory private. A fresh fixture changes the signing keys and block hashes. The short rehearsal is excluded from the export.
