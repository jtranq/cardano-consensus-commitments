# Replaying the same competing Cardano blocks

The [live fork trial](VALIDATION.md) saw a 21.303 ms validation p99 increase on one relay. In that experiment the enabled and control nodes saw different arrivals. In the local follow-up one machine's wall clock also moved relative to the runtime clock. Can we reproduce a validation penalty with the arrival order fixed and measure where the time goes?

## Design before timing

Use the [compact implementation](LONG-SYNC.md) with the [fixed workload](SCHEDULE.md). Generate a private enabled chain and a disabled chain once. Use the same 8,919 signed payments, 2,875 initial pool weights, 1,026 main blocks at 42-slot intervals and four private epochs in both. Each epoch lasts 14,000 slots. The active slot coefficient is one and the security parameter is 700. Check that both modes have identical transaction bodies, slots and parent relationships. The two networks have different genesis hashes and signed headers. Within a mode require byte-identical blocks across repetitions.

At each positive height divisible by eight and at the first height of each new epoch, first deliver an empty sibling signed for the preceding slot. Deliver the next main block before its parent. The sibling should remain selected. Then deliver the parent. The longer branch should cause a one-block rollback and two ledger pushes. Check the tip after every arrival and require explicit switch events. These 130 switches include a change of branch from the previous epoch at slot 42,000. This schedule tests short forks. It does not reproduce a particular live fork.

Use six rounds. Each round uses a control, a second identical control and an enabled replay. Cover each permutation once in lexicographic order of the labels `off`, `on`, `repeat`. Start each replay in a fresh process and database on the same two Linux CPUs with swap disabled. Use two GHC capabilities and a 512 MiB heap limit. Record CPU and memory conditions. Separate build checks and rehearsals from measured runs. Keep failed measurements visible.

Measure each candidate from its first ledger push to `ValidCandidate`. Separately report the interval from its last push to that endpoint for comparison with the live trial. Include all candidates, even those later orphaned. Compute p99 per process by nearest rank. Compare enabled p99 against control p99 and report the median and range of the six paired differences. Also compare the two identical controls. Report ordinary extensions and switches separately.

Use GHC event time for ledger application, forced reward completion, commitment computation, selection and collection pauses. Count only the union of overlapping collection intervals. Record the chain selection thread's allocation counter and whole-process heap allocation and peak resident memory. Check the same thread before subtracting counters. The trace itself has a cost. Correlation with a collection cannot identify which allocation caused it.

This experiment isolates validation in ChainDB. It excludes network transport, live forging and synchronization. It cannot certify the [mainnet acceptance criteria](READINESS.md).

## Checking the cost of the markers

The local rehearsal reproduced the selected tip after each arrival. It also recorded the three forced reward completions. Before the Linux comparisons we added a sensitivity check. Repeat all six rounds with the same source, binary options and inputs except for disabling the ledger application and commitment phase markers in the consensus package. Keep the ChainDB, allocation, collection and reward measurements. Run the original design first and report the two builds separately. Commitment markers run more often with the feature enabled and can change allocation and collection timing themselves.

The [ledger marker](https://github.com/jtranq/cardano-ledger/commit/1b9b2ad0b4ff6af299258bd370cfe0d0a25ba11d) is off by default. The [block exporter and replay driver](https://github.com/jtranq/ouroboros-consensus/commit/ffb274155a356fc5444ecaaccbe5dd15733a2637) are confined to the database synthesizer. The inputs contain signed blocks and public genesis configuration. Replaying them requires no signing keys.

## Reproduction

Use the [Python dependencies](READINESS.md#reproduce-the-replay) to check the [exported schedules and event records](results/readiness/fork-replay) from the repository root. The checker verifies the payment signatures and reconstructs every body hash. It checks parent links, the main and competing commitments against recovered stake snapshots, all adoption events and the timing arithmetic. Node replay performs KES and ledger validation. The Python checks do not independently execute the reward or stake rules.

```sh
out=results/readiness/fork-replay
(cd "$out" && shasum -a 256 -c SHA256SUMS)
python3 readiness/fork_compare.py "$out"
```

To run the experiment again use a fresh Linux build directory and the [native build prerequisites](REPRODUCE.md#build-and-acquire-the-fixture). Use GHC 9.6.7 and Cabal 3.12.1.0. Install the Protocol Buffers compiler and development packages for Snappy and liburing. For static libraries build the Cardano fork of libsodium and libsecp256k1 with `-fPIC`. Put their `pkg-config` files and BLST's on `PKG_CONFIG_PATH`. On Linux the examples below assume the pinned libsodium provides the VRF functions directly.

Use Bash and select two allowed CPU numbers on separate physical cores. The machine or its cgroup must have swap disabled. Each fresh replay uses the same exported schedule. The runner excludes the rehearsal. The second build keeps the reward and ChainDB markers. Verify the results with the same checker.

```sh
set -eu
umask 077
build="$PWD/.work/replay-build"
lab=$(mktemp -d)
cp results/readiness/{traffic.csv,weights.json} "$lab/"
out="$lab/evidence"
mkdir "$out"
cp results/readiness/fork-replay/*.cbor.gz "$out/"
python3 readiness/fork_schedule.py "$out" --unpack "$lab/data"
bash devnet/build.sh "$build" fork-replay
cp "$build/scheduled" "$build/marked"
cpus=6,7
run_series() {
  taskset -c "$cpus" python3 readiness/fork_runner.py "$build/$1" "$lab/data" "$lab/test-$1" --smoke
  taskset -c "$cpus" python3 readiness/fork_runner.py "$build/$1" "$lab/data" "$out/$1"
}
run_series marked
(
  cd "$build"
  sed -i 's/flags: +commitment-trace/flags: -commitment-trace/' cabal.project
  opts=(--enable-optimization=1 --disable-benchmarks --disable-documentation
        --disable-library-profiling --disable-executable-profiling)
  cabal build exe:db-synthesizer "${opts[@]}"
  cp "$(cabal list-bin exe:db-synthesizer "${opts[@]}")" reduced
)
run_series reduced
python3 readiness/fork_compare.py "$out" --write
python3 readiness/fork_compare.py "$out"
```

To generate new private blocks use a short path for sockets. Supply the [compact node without extra markers](LONG-SYNC.md#reproduction) as `$node` and use `cardano-cli` 11.7.0.0. Keep the private workspace separate from the export. The generator recovers active pool weights by restarting the node on the signed main chain at each epoch. Disposable keys change the hashes between generations.

```sh
private=$(mktemp -d /tmp/cc-replay-XXXXXXXX)
cp results/readiness/{traffic.csv,weights.json} "$private/"
python3 readiness/fork_schedule.py "$private/export" \
  --generate "$build/marked" "$node" "$(command -v cardano-cli)" "$private/work" \
  --unpack "$private/data"
```
