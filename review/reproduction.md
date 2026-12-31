# Reproduction guide

Run these commands from the repository root. To try a proof without installing dependencies, see the [v2 openings](#verify-v2) or [v1 examples](#verify-the-example-proofs).

## Choose a check

Run `python3 scripts/check_review.py` to check the current checkout. It verifies the build revisions, artifact checksums, local links, recovery records and generated figures. It does not compile the node or repeat the experiments.

| Operation | Prerequisites and scope |
| --- | --- |
| [Snapshot](../README.md#start-reviewing), `recovery`, `integrated-recovery`, `primed-recovery` or `rejection` | Bash and Python 3.11+. Reads local records. |
| `--archives` or individual report checks | [Install the pinned Python packages](../results/benchmarks.md#reproduce-the-replay) with `python3 -m pip install -r requirements.txt`. For `--archives` and `--evidence v2-praos`, install system libsodium (Debian or Ubuntu `libsodium23`) as well. Reprocesses retained evidence. |
| `--evidence vectors` | [Native prerequisites](../specification/v1.md#cross-language-check), GHC 9.6.7, Cabal 3.12.1.0 and Python with `cbor2`. This is the only archive command that builds Haskell. On a fresh machine, follow the linked instructions to fetch both package indexes first. |
| [Fresh experiments](../results/benchmarks.md#experiment-index) | Separate build environment, original inputs and hardware suited to the workload. |

Use a check name from the [evidence table](../results/benchmarks.md#evidence-by-build) in `python3 scripts/check_review.py --evidence NAME`. For example, `python3 scripts/check_review.py --evidence replay` rechecks the retained replay results. For all retained reports run `python3 scripts/check_review.py --archives`. The [manifest](manifest.json) lists the exact revisions and commands.

To reproduce the [original review snapshot](https://github.com/jtranq/cardano-consensus-commitments/tree/review-v0.1.0), first run `git switch --detach review-v0.1.0` in a clean clone. Use `main` for the current instructions and CI checks.

## Verify v2

For continuous verification, see the [checkpoint export and standalone client](praos.md#standalone-replay), [historical state extraction](praos.md#recovering-the-historical-starting-state) and [pinned Praos differential test](praos.md#pinned-differential-test). Install libsodium for those checks and for `--archives`.

Use `main` for the [v2 experiment](../specification/v2.md). To reproduce the frozen v1 node, use `git switch --detach v1-frozen` in a separate checkout. The tag points to [`4fcfcb6`](https://github.com/jtranq/cardano-consensus-commitments/tree/4fcfcb69af146360c1b6c598138d836640c0a5ec).

These examples use only Python 3.11+ and the standard library. Treat the listed roots as trusted test inputs. A real client must obtain them independently. The first command checks an epoch 2 issuer’s stake and registered VRF hash against an epoch 1 header. It should return `2520001/7200001`. The second checks transaction inclusion.

```sh
python3 scripts/verify_v2.py results/readiness/v2/pool.json \
  --network 20261228 --slot 307 --epoch 1 \
  --root f1fe5c0ee98306df91907dbff5d87f679e1a4671f435c5279c5e078914cf7706 \
  pool --target-epoch 2 --amount 252000100000000 --total 720000100000000 \
  --pool-id f399311099d8a677659011076534b67d50397bf3a566ee8d309f0894 \
  --vrf-hash 4b942ff1aeb229308057f5165c06d8ddcb9727f758e1ec80c5373cf85d29f0e2

python3 scripts/verify_v2.py results/readiness/v2/transaction.json \
  --network 20261228 --slot 16 --epoch 0 \
  --root ad100f69a789e23bde872fa4d5d6d8a6ce176a43291769908b2cd1ab2f4c8fd0 \
  transaction --index 0 --tx-id 625c7e584329d78c0c6211f574a31fc167f1b33b89876731559cfb63ae13b3a6
```

Install `requirements.txt` and run `python3 scripts/check_review.py --evidence v2-election` to reconstruct the examples, compare the signed private headers and check the archived mainnet issuer keys. The [results](../results/benchmarks.md#forecasting-the-next-issuer) separate the private signatures from the hypothetical mainnet root.

For a fresh private run use the native prerequisites below and the stock tools from the [candidate workflow](../.github/workflows/candidate.yml). Put `cardano-cli` and `cardano-node` from the 11.2.4 distribution on your path. Use a fresh output directory. The cluster generates temporary credentials and a new chain each time.

```sh
work="$PWD/.work/review-build/v2"
bash devnet/build.sh "$work" v2 --negative
python3 readiness/election_trial.py .work/v2-output --run "$work" \
  "$(command -v cardano-cli)" "$(command -v cardano-node)"
```

To repeat the historical extraction, supply the [replay database](../results/benchmarks.md#thirty-mainnet-epochs-and-local-relays) with `ledger/191116786/state` and immutable chunks 08847 through 08867. Set `DB` to that database directory. The extractor checks the pinned state SHA-256. Only use the trusted replay fixture. With both runs available, generate a new set of examples and then check them.

```sh
python3 readiness/election_snapshot.py .work/v2-output --db "$DB"
python3 readiness/election_trial.py .work/v2-output --publish
python3 readiness/election_trial.py .work/v2-output
```

## Verify the example proofs

With Python 3.11 or later, check a transaction and a pool weight across a private epoch boundary using the [v1 format](../specification/v1.md). The verifier uses only the standard library. These [signed headers](../results/devnet/boundary.json) supply test anchors. A live client must authenticate the headers independently.

```sh
python3 scripts/verify_v1.py specification/vectors/transaction.json \
  --network 20261224 --slot 199 --epoch 1 --index 0 \
  --root b56de035714a62bcb653cfe82a870843fed8a41b86c2cc682896a588c22dd48b \
  --tx-id f3ca815cea518b5108849fdf5fce98feca4f213ddd37ee2a797d2a17258d05ad

python3 scripts/verify_v1.py specification/vectors/pool.json \
  --network 20261224 --slot 201 --epoch 2 --index 0 \
  --root 530556355b2dfb89fbf159433c3847a8c9245f672c96bb6bd8f5fbab5ae0693c \
  --pool-id 87b1d2eaf2faf7bf433478fddcad5dfa493f207cb938978c9d19ef68 \
  --amount 720004400000000 --total 720004400000000
```

Changing a slot or amount invalidates the proof. The [v1 vectors](../specification/v1.md#conformance-vectors) include multi-pool paths. The older `scripts/verify.py` checks the three-child format.

[Check two private headers across an epoch boundary](../results/benchmarks.md#check-two-headers-without-running-a-node) with Python. The example reconstructs both roots from complete inputs. Its fixed header hash is a test anchor. It cannot establish chain selection or settlement.

## Test the full candidate

The [candidate workflow](../.github/workflows/candidate.yml) runs on pushes to `main`, pull requests and manual dispatch. It builds the pinned `lean`, `zero`, `resume` and `v2` nodes in separate jobs. The v1 jobs exercise competing branches. The v2 job checks the two epoch transitions above. A successful library check alone cannot establish that the node uses the right cache after a fork.

Use GHC 9.6.7, Cabal 3.12.1.0, the [native dependencies](../results/benchmarks.md#reproduce-the-pilot) and the packages in [requirements.txt](../requirements.txt). Set `stock` and `cli` to the unmodified node and CLI from the Cardano node 11.2.4 release. The workflow checks the Linux archive's SHA-256 before extracting it.

```sh
work="$PWD/.work/candidate"
bash devnet/build.sh "$work" lean --negative
python3 readiness/lifecycle.py "$work" "$cli" "$stock"
```

The build runs the codec and commitment tests before compiling the faulty producer. The [cluster](../readiness/lifecycle.py) checks rejection of missing and wrong commitments, recovery from an on-disk snapshot and adoption of a competing chain after stake changes. It generates temporary keys and deletes the databases after the run. Both branches are captured before the switch. The [Haskell checker](../devnet/lifecycle/Main.hs) then applies and reapplies the blocks and compares cached roots with full derivation from ledger state. The check also restores the serialized ledger with its corresponding in-memory UTxO tables. It relies on the live node test for recovery of the tables from disk.

This job tests correctness on a short local network. It does not measure performance or change the [acceptance criteria](../results/benchmarks.md#acceptance-criteria).

For the [zero active stake candidate](../specification/v1.md#zero-active-stake) use a separate directory. The build also runs the Haskell adapter against both corpora. The standalone Python verifier requires `--allow-zero-stake` for a zero-total opening. Use this option only for a chain that adopted that rule.

```sh
work="$PWD/.work/review-build/zero"
bash devnet/build.sh "$work" zero --negative
python3 readiness/lifecycle.py "$work" "$cli" "$stock"
```

For the [frozen candidate](implementation.md#frozen-private-candidate), run the successor translation and the signed recovery workload. The last command measures derivation with five different amounts of replay. CI uses `--smoke` to check agreement with fresh derivation in two rounds per depth.

```sh
work="$PWD/.work/review-build/resume"
bash devnet/build.sh "$work" resume --negative
python3 readiness/lifecycle.py "$work" "$cli" "$stock" --successor
mkdir -p "$PWD/.work/review-build/depths"
cp results/readiness/preparation/boundary.cbor.gz "$PWD/.work/review-build/depths/"
python3 readiness/recovery_boundary.py "$PWD/.work/review-build/depths" --build "$work"
```

## Rerun the experiments

Start with the [experiment index](../results/benchmarks.md#experiment-index). The [integrated pilot](../results/benchmarks.md#reproduce-the-integrated-pilot) runs both source builds on one Linux guest with swap disabled. The [30-epoch comparison](../results/benchmarks.md#reproduce-the-eight-pairs) needs a ledger checkpoint and historical blocks. The [three-host trial](../results/benchmarks.md#reproduce-the-longer-three-host-trial) needs separate machines. Neither requires GPU acceleration.

The [four-way comparison](../results/benchmarks.md#reproduce-the-live-comparison) adds the revised producer. Check its retained measurements with `python3 scripts/check_review.py --evidence primed` and the snapshot comparison with `python3 scripts/check_review.py --evidence primed-restore`.

The [relay comparison](../results/benchmarks.md#reproduce-the-relay-comparison) allows exact replay from the published signed inputs or fresh generation of private chains. Both paths run one validator at a time. Recheck the stored results with `python3 scripts/check_review.py --evidence relay`. The rental cost about US$0.10.

The [README estimate](../README.md#start-reviewing) covers temporary rentals. The [integrated pilot](../results/benchmarks.md#integrated-environment-and-cost) cost about US$0.26. The [revised producer trial](../results/benchmarks.md#live-results-after-preparing-stake) cost about US$0.09. The [initial Linux replay](../results/benchmarks.md#limits-and-evidence) cost about US$0.43 and the [first three-host pilot](../results/benchmarks.md#evidence-and-cost) cost US$2.18. Prices, machine availability and retries affect the total. Rechecking the retained records does not require a rental.

The [allocation study](../results/benchmarks.md#reproduce-the-allocation-comparison) ran locally without a rental. Use `python3 scripts/check_review.py --evidence allocation` to recompute the results from counters. Recomputing the mainnet roots also requires the original transaction IDs.

Before a new performance trial, [check the Linux host](../results/benchmarks.md#check-the-linux-environment). The [swap-free comparison](../results/benchmarks.md#reproduce-the-linux-comparisons) uses an isolated CPU partition and a separate upstream build. Earlier timings remain measurements of their original environments.

The [two swap-free Linux trials](../results/benchmarks.md#cost-of-both-linux-trials) together cost about US$3.40, including the interrupted attempt and full retry. Use `python3 scripts/check_review.py --evidence linux-relay` or `python3 scripts/check_review.py --evidence linux-replay` to check the retained records locally. For a fresh historical replay follow the [retry conditions](../results/benchmarks.md#historical-replay-interruption-and-retry).

The [memory investigation](../results/benchmarks.md#memory-diagnostic-design) cost about US$3.19 for six more replays. Use `python3 scripts/check_review.py --evidence memory-trace` to compare the two heap settings. The [epoch 659 analysis](../results/benchmarks.md#where-memory-rose) also covers the 18 original processes.

The [long relay comparison](../results/benchmarks.md#reproduce-the-optimized-relay-comparison) cost about US$0.13 on one VM. Run `python3 scripts/check_review.py --evidence comparison` to check the 32 retained runs with Python and the review dependencies. The checker reconstructs the paired chains from the archived transfers and headers. It does not need the node binaries or any signing keys.

The [three-host Plutus trial](../results/benchmarks.md#reproduce-the-three-host-trial) compared the optimized node and upstream with 10,734,520 initial UTxOs per site. Run `python3 scripts/check_review.py --evidence sites` to recheck the retained data or add the full allocation check using `python3 readiness/sites_report.py results/readiness/sites --regenerate`.

The [rollback limit experiment](../results/benchmarks.md#reproduce-the-rollback-limit-experiment) cost about US$0.36 including both builds and the diagnostic probes. Run `python3 scripts/check_review.py --evidence window` to verify the retained inputs, traces and summary without building a node.

To [compare replay with and without per-block exports](../results/benchmarks.md#removing-per-block-replay-exports), prepare the [Linux inputs](../results/benchmarks.md#reproduce-the-linux-comparisons) and reserve time for eight full replays. Use an empty output directory on a memory filesystem and set `REPLAY_STOP_AT` to a Unix timestamp. The upstream binary provides a build comparison only. All timed runs use the historical adapter.

```bash
bash scripts/build.sh "$base/aggregate-replay" aggregate-replay
sudo bash readiness/qualify.sh "$account" "$cpus" /dev/shm/aggregate "$py" aggregate \
  "$base/upstream-replay" "$base/aggregate-replay" "$data" --deadline "${REPLAY_STOP_AT:?}"
"$py" readiness/aggregate_replay.py /dev/shm/aggregate --reference "$data"
```

For a temporary host, start a second process on an independent controller before replay. Set `host` to an SSH alias with a verified host key and noninteractive access. Run the command below with the same deadline and remote output directory. Use a fresh destination for each experiment. Restarting the same command rechecks previously copied checkpoints.

```bash
bash readiness/pull_checkpoints.sh "$host" /dev/shm/aggregate "$base/checkpoints" "$REPLAY_STOP_AT"
```

After each pass the launcher publishes a numbered directory with process records, build metadata, host samples and checksums. The controller copies each directory over SSH and verifies it before waiting for the next one. It needs the [Python packages](../requirements.txt). A stopped controller cannot copy new files. Keep the controller powered or use a host with independent storage. Check any retained prefix with `python3 readiness/aggregate_replay.py "$base/checkpoints/3" --checkpoint`. Only a complete eight-pass archive can produce the final report.

The first [export-free attempt](../results/benchmarks.md#interrupted-export-comparison) cost US$5.663 before the rental expired. The updated estimate includes this additional comparison. Rechecking the seven observed summaries is free.

For the [frozen node comparison](../results/benchmarks.md#frozen-node-comparison) repeat the [integrated pilot commands](../results/benchmarks.md#reproduce-the-integrated-pilot) with a new output directory. Build with `bash devnet/build.sh "$base/resume" resume` and supply `"$base/resume"` as the candidate for both workloads. Keep the original genesis input.

For the [full-size pair on delayed links](../results/benchmarks.md#full-size-test-on-one-guest), set `out` to the directory containing both `sync` and `live` results. The driver checks the binary hashes and build plans against them. It uses guest CPUs 0 through 8. Use a host with swap disabled and enough space for three ledger databases. The second command regenerates the initial funds files for verification.

```sh
python3 readiness/local_sites.py "$base/paired" --integrated "$out" --run "$base/upstream" "$base/resume" "$cli"
python3 readiness/local_sites.py "$base/paired" --integrated "$out" --regenerate
```
