# Signed blocks on a fixed schedule

In the [live Linux trial](LINUX.md) the baseline and combined producers saw the same payments. They often packed those payments into different blocks. The producers also won different slots. A slow block in one run could have no equivalent in the other. To estimate the cost of commitments we first need to measure how much the same baseline varies across runs.

## Design

Use the existing private Conway rules for baseline, transaction only, stake only and combined. Include a second baseline called `repeat` that runs the same executable on the same fixture as `off`. Compare each mode to `off` within the same round. Keep the full [acceptance criteria](READINESS.md) unchanged.

Forge 1,026 signed blocks every 42 slots starting at slot zero. Use the 8,919 synthetic payments from the [existing workload](READINESS.md#private-network-design). Include one empty block before and after the 1,024 batches. Keep the 2,875 pool weights, 14,000-slot epochs and security parameter of 700. Set the private genesis active slot coefficient to one so the signing pool can forge at every scheduled slot. This is a laboratory setting. The effort of winning slots on a live network is outside this measurement.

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

Repeat the full design on the same host using the original private credentials, genesis files and payments. Require identical signed header sequences for corresponding modes. Use the median difference in live bytes from the baseline at each forced collection as a diagnostic. Assess peak process RSS in the runs without profiling. Compare cold root construction from the [same 30 mainnet distributions](ISOLATION.md#reproduction). Run both builds sequentially. Host conditions may drift between builds.

```sh
compact="$PWD/.work/compact-build"
candidate="$lab/results/compact"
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
