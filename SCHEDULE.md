# Signed blocks on a fixed schedule

In the [live Linux trial](LINUX.md) the baseline and combined producers saw the same payments. They often packed those payments into different blocks. The producers also won different slots. A slow block in one run could have no equivalent in the other. To estimate the cost of commitments we first need to measure how much the same baseline varies across runs.

**The compact cache reduced extra live memory by 88% at the final checkpoint. The prototype still missed the original limits for peak RSS, validation and synchronization in some comparisons.** We have deferred the next multi-host trial.

Both builds reproduced the same signed chains across 170 measured runs. Each process forged and adopted 1,026 blocks containing all 8,919 synthetic payments. All four modes had identical body hashes and active stake weights. Each enabled header added 34 bytes. The ordinary private node replayed 16 prefixes per build. An independent Python calculation matched the header fields using the payments and the pool weights reported by that node.

The [longer synchronization trial](LONG-SYNC.md) repeats the comparison over 8,194 blocks and measures intermediate progress on both links.

## Memory

The [original build](results/readiness/schedule/summary.json) stored the last pool key and the intermediate hashes as byte strings. Rollback history keeps hundreds of partial computations reachable. A 32-byte hash can keep an entire pinned allocation block live. The [compact build](results/readiness/compact/summary.json) stores the retained values in short byte strings that can move during garbage collection. It preserves the hashing rules, header format and snapshot encoding.

The table reports paired changes from the commitments-disabled baseline. Peak resident memory (RSS) is the high-water mark of the whole process. The last two columns show additional live heap bytes after a forced major collection at block 1,026 in separate profiling runs.

| Comparison | Original median peak RSS | Compact median peak RSS | Original extra live bytes | Compact extra live bytes |
| --- | ---: | ---: | ---: | ---: |
| Repeated baseline | +0.06% | +0.27% | −10,240 | −2,804 |
| Transactions | +0.25% | +0.34% | 192,724 | 156,488 |
| Stake | +2.36% | +0.98% | 2,357,336 | 157,324 |
| Combined | +2.52% | +1.35% | 2,475,512 | 294,748 |

Peak RSS exceeded the 2% limit in nine of ten combined comparisons before the change and one of ten after it. The largest increases were 4.88% and 2.13%. The [measurements at all eleven heights](results/readiness/compact/comparison.json) show the memory reduction throughout the run. The largest sampled total for constructors named directly by the commitment modules was under 45 KB in both builds. These constructor counts exclude referenced arrays and unused space in the allocator. The paired experiment supports the pinned memory explanation but does not directly measure which objects share a page.

The smaller retained state has a cost. For a cold streaming root from decoded pool rows the median time rose from 1.678 to 1.800 ms. Cumulative allocation rose from 9.34 to 9.88 MB per root. All 1,200 measurements across two implementations, two builds and 30 archived mainnet epochs agreed with the replay roots. In the scheduled combined runs total heap allocation over baseline rose from 1.62% to 1.65%. Peak memory and cumulative allocation answer different questions.

## Validation and forging

The [separate interleaved trial](results/readiness/validation/summary.json) collected all 51,300 validation intervals. Each entry gives the median difference in p99 across ten pairs and the largest increase in parentheses. The final column reports the corresponding peak RSS changes. Validation runs from the start of the ledger push to the valid candidate event for the same block. The earlier timing trials measure the wider interval through ChainDB adoption.

| Comparison | Forging p99 | Validation p99 | Peak RSS |
| --- | ---: | ---: | ---: |
| Repeated original baseline | +0.010 (+0.059) ms | −0.340 (+0.518) ms | +0.08% (+2.96%) |
| Original combined | +0.107 (+0.128) ms | +0.179 (+0.765) ms | +2.08% (+3.27%) |
| Compact combined | +0.084 (+0.131) ms | +0.740 (+1.216) ms | +0.53% (+1.42%) |
| Compact baseline versus original baseline | +0.007 (+0.092) ms | −0.245 (+0.936) ms | +0.07% (+1.28%) |

The compact build exceeded the 1 ms validation limit in two of ten comparisons. Both baseline comparisons also varied considerably. The data do not establish how much of the change in validation latency came from the new representation. The interleaved run includes additional trace work and is reported separately from the earlier memory results.

## Cold synchronization and recovery

All 72 fresh peers recovered the expected tip and stake root. The table gives the median of the six paired time changes per simulated link. The range shows how far apart two runs of the identical baseline could be. Each link was limited to 100 Mbit/s.

| Build | Round trip | Repeated baseline range | Combined median | Combined range |
| --- | ---: | ---: | ---: | ---: |
| Original | 90.84 ms | −4.59% to +5.11% | +1.40% | −0.39% to +4.79% |
| Original | 209.39 ms | −1.52% to +10.10% | +1.75% | −3.34% to +3.52% |
| Compact | 90.84 ms | −3.52% to +2.29% | −0.01% | −3.87% to +3.03% |
| Compact | 209.39 ms | −4.74% to +3.40% | +3.25% | −0.50% to +7.42% |

The [previous Linux report](LINUX.md) compared the two median times directly. Using that statistic on the compact runs gives +0.79% and +2.72%. The longer link missed the 1% target under both summaries. Even identical baselines varied by more than the target. A longer chain would help separate connection setup and scheduling effects from the cost per block. Four epochs on a private chain with accelerated slots cannot resolve a sub-percent mainnet effect.

The compact node [rejected both invalid headers](results/readiness/validation/scenarios.json) before adoption. It resumed from a snapshot and switched chains across an epoch boundary with a 19-block rollback. Three [stake-changing forks](results/readiness/validation/divergence.json) rolled back 68, 71 and 64 blocks. Each removed a 100 ADA payment. The node recovered the winning tip and active stake root after each restart.

## Check the exports

The [original design](https://github.com/jtranq/cardano-consensus-commitments/blob/af3e4da/SCHEDULE.md), [cache comparison](https://github.com/jtranq/cardano-consensus-commitments/blob/398265b/SCHEDULE.md) and [validation protocol](https://github.com/jtranq/cardano-consensus-commitments/blob/22ef4fb/SCHEDULE.md) describe the three stages. One Ryzen 9 7900 host ran the jobs under Linux with one logical CPU per physical core and a 119.95 GiB memory limit. No measured run recorded swap traffic or CPU quota throttling. The fixture uses mainnet pool weights and synthetic payments. The 30-epoch [mainnet ledger replay](PILOT.md) used an earlier build. This trial used simulated links on a single host. The compact build still needs a full mainnet replay and a live multi-host trial.

The exports share one copy of the signed headers, synthetic transactions and stake vectors under `schedule`. The checker verifies payment signatures, header linkage, matched block body hashes, commitment values and measured endpoints. It relies on the node for KES and ledger validation. Repeating that validation requires rerunning the trial. The [peer digests](results/readiness/validation/peers.sha256) identify the stock and wrong-network fixtures used for rejection tests.

```sh
base=results/readiness
for d in schedule compact validation
do
  (cd "$base/$d" && shasum -a 256 -c SHA256SUMS)
done
python3 readiness/scheduled_memory.py "$base/schedule" "$base/compact"
python3 readiness/scheduled_validation.py "$base/schedule" "$base/validation"
```

## Design

Use the existing private Conway rules for baseline, transaction only, stake only and combined. Include a second baseline called `repeat` that runs the same executable on the same fixture as `off`. Compare each mode to `off` within the same round. Keep the full [acceptance criteria](READINESS.md) unchanged.

Forge 1,026 signed blocks at intervals of 42 slots starting at slot zero. Use the 8,919 synthetic payments from the [existing workload](READINESS.md#private-network-design). Include one empty block before and after the 1,024 batches. Keep the 2,875 pool weights, 14,000-slot epochs and security parameter of 700. Set the private genesis active slot coefficient to one so the signing pool can forge at every scheduled slot. This is a laboratory setting. The effort of winning slots on a live network is outside this measurement.

The database synthesizer validates the scheduled payments through the mempool ledger interface. It calls the existing block forger and waits for ChainDB to adopt each block. Reject a missed slot, failed adoption or change to the ordered payments. Require the same body hashes and active stake weights in every mode. Require repeated runs within a mode to reproduce the same header bytes. The header chains across modes differ because the field and network magic differ.

Run ten rounds of five fresh processes. Each mode appears twice at each position and follows every other mode twice. Measure the time from entry into block forging to evaluation of the signed header hash. Measure the interval from that point through synchronous ChainDB adoption separately. Adoption includes queuing, validation and storage work. It differs from the live validation trace interval. Record per-process peak RSS, heap allocation and maximum residency. Use nearest-rank p99 within a run. Report the full range and median of paired differences. Whole-process elapsed time includes transaction validation and setup.

Run two further rounds with a major collection after every 100 blocks and at the tip. Measure live bytes and heap capacity at the same heights. Capture GHC heap profiles by closure type. Exclude these runs from latency comparisons. Both the forced collections and profiling change the workload.

Independently replay the end of every epoch present in each chain through an ordinary private node. Check the header roots in Python. For fresh peer synchronization use all six orders of the two baselines and combined mode on each simulated link. This tests cold catch-up against the same body sequence in every run. Report paired differences and compare with baseline variability.

A single shared machine and synthetic payments cannot establish mainnet readiness. An additional multi-host trial depends on resolving the controlled regressions first.

## Reproduction

Use the [Linux prerequisites](WAN.md#reproduction) and a cgroup with swap disabled. The [synthesizer commit](https://github.com/jtranq/ouroboros-consensus/commit/7a0b2e4e9ed71fe8735bd93f93911220ebabf558) extends the offline tool only. Use a short private temporary path for the node sockets. Select one logical CPU per physical core with `lscpu -p=CPU,CORE` and adapt the mask as needed.

```sh
set -eu
build="$PWD/.work/schedule-build"
lab=$(mktemp -d /tmp/cc-fixed-XXXXXXXX)
out="$lab/results/schedule"
mkdir "$lab/results"
cp results/readiness/weights.json "$lab/results/"
bash devnet/build.sh "$build" schedule
taskset -c 0-11 python3 readiness/scheduled.py "$build/scheduled" "$build/honest" \
  "$(command -v cardano-cli)" results/readiness "$lab/work" "$out"
python3 readiness/scheduled_report.py "$out" --write
python3 readiness/scheduled_report.py "$out"
```

## Compact cache comparison

The first local rehearsal found higher live memory after a full collection in the stake modes. The [candidate](https://github.com/jtranq/cardano-ledger/commit/ae4749768069cc88c9f10798fd8e04d6c91cdc58) retains the last pool key and intermediate hashes as short byte strings. This tests whether the small values retained by rollback history keep larger pinned allocations alive. It leaves the leaf encoding, tree construction and signed commitment unchanged.

Repeat the full design on the same host using the original private credentials, genesis files and payments. Require identical signed header sequences for corresponding modes. Use the median difference in live bytes from the baseline at each forced collection as a diagnostic. Assess peak process RSS in the runs without profiling. For the cold root comparison use the 30 mainnet distributions in `$data/measure/0-on.pools` from the [historical replay](READINESS.md#reproduce-the-replay). Run both builds sequentially. Host conditions may drift between builds.

```sh
compact="$PWD/.work/compact-build"
candidate="$lab/results/compact"
data="$PWD/.work/mainnet"
bash devnet/build.sh "$compact" compact
taskset -c 0-11 python3 readiness/scheduled.py "$compact/scheduled" "$compact/honest" \
  "$(command -v cardano-cli)" results/readiness "$lab/work2" "$candidate" --reuse "$lab/work"
for f in "$out"/*.cbor.gz
do
  cmp "$f" "$candidate/$(basename "$f")"
done
python3 readiness/scheduled_report.py "$candidate" --inputs "$out" --write
cp results/readiness/0-on.csv "$lab/results/"
for b in "$build" "$compact"
do
  target="$out"
  if [ "$b" = "$compact" ]
  then
    target="$candidate"
  fi
  (cd "$b" && cabal build exe:commitment-pair)
  bench=$(cd "$b" && cabal list-bin exe:commitment-pair)
  taskset -c 0-11 python3 readiness/pool_cost.py "$bench" "$data/measure/0-on.pools" \
    results/readiness/0-on.csv "$target/pools.csv"
done
python3 readiness/scheduled_memory.py "$out" "$candidate" --write
```

## Interleaved validation measurements

In a separate timing run the [ChainDB tracer](https://github.com/jtranq/ouroboros-consensus/commit/13d4c632864fe207f94de1d3dc4bac398cf03837) records the time between starting a ledger push and accepting the candidate with the same slot and hash. It rejects overlapping or mismatched events. Require one interval within the adoption window of every scheduled block. Use the same ten-round balanced order with five labels. Run the original baseline twice, original combined, compact baseline and compact combined. Compare each combined run with the baseline from its own executable. The two original baseline runs estimate variability. Comparing baselines across executables also checks for unrelated differences between builds.

```sh
old="$PWD/.work/validate-original"
new="$PWD/.work/validate-compact"
bash devnet/build.sh "$old" validate-original
bash devnet/build.sh "$new" validate-compact
taskset -c 0-11 python3 readiness/scheduled_validation.py "$out" "$lab/results/validation" \
  --run "$old/scheduled" "$new/scheduled" "$lab/work"
```

For the recovery cases use the stock Cardano node 11.2.4 and the wrong-network fixture from the [precompute build](ISOLATION.md#reproduction).

```sh
plain="$PWD/.work/plain"
bash devnet/build.sh "$plain" precompute
python3 devnet/scenarios.py "$compact/honest" "$(command -v cardano-cli)" "$(command -v cardano-node)" \
  "$plain/incompatible" "$lab/results/validation"
python3 readiness/divergence.py "$compact/honest" "$(command -v cardano-cli)" "$lab/results/validation"
```
