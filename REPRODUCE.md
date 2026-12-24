# Reproducing the mainnet comparison

Use a disposable directory. For the two-subtree prototype see the [transaction and stake comparison](#transaction-and-stake-comparison). The original benchmark scripts download roughly 1.5 GB and expand a partial database. The audit exports a flat index during replay. Building the Haskell dependencies from scratch requires additional space and time.

## Build and acquire the fixture

The reference build used GHC 9.6.7, Cabal 3.12.1.0, Python 3.11.8, `cbor2` 5.6.5, [Cardano libsodium with VRF support](https://github.com/input-output-hk/libsodium/tree/dbb48cce5429cb6585c9034f002568964f1ce567), libsecp256k1 0.6.0 and BLST 0.3.14. Use the [consensus build prerequisites](https://github.com/IntersectMBO/ouroboros-consensus/blob/88ae3dbc203891130b77247d9efd0f5606da1533/CONTRIBUTING.md) with the native libraries visible to `pkg-config`. Also install Git, Bash, curl, shasum, zstd, tar and GNU or macOS `/usr/bin/time`. The system copy of libsodium may lack `crypto_vrf_ietfdraft03_verify`. The measured build used libsodium 1.0.20 plus the pinned VRF static archive. To use that layout, set `VRF_ARCHIVE` to the absolute path of the built `libsodium.a`. For a separate VRF build set `DO_NOT_UPDATE_CONFIG_SCRIPTS=1` when running `./autogen.sh` and point `PKG_CONFIG_PATH` at that installation before dependency resolution. Run the following commands from the root of this repository.

```sh
mkdir -p .work
python3 -m venv .work/venv
. .work/venv/bin/activate
python -m pip install cbor2==5.6.5
scripts/build.sh
scripts/fixtures.sh
```

The build script pins both forks and the Haskell package indexes. It includes just the experimental package from the ledger fork. The rest of the ledger dependencies come from the consensus release plan. The benchmark is built with `-fcommitment-bench`. Leaving `CARDANO_COMMITMENT_BENCH` unset selects the baseline.

The fixture is a mainnet snapshot from [epoch 674](https://aggregator.release-mainnet.api.mithril.network/aggregator/artifact/cardano-database/e5537675e997a156e9745c3b9f9dfcecab03cba1031fc487123a37a2837fbd69), immutable chunks `09535` through `09554` and the [11.2.4 mainnet configuration](https://github.com/IntersectMBO/cardano-node/tree/11.2.4/configuration/cardano). Mithril hosts the benchmark input. The proof verifier has no dependency on Mithril. The [checksums](fixtures.sha256) identify the exact files used. They establish reproducibility, not chain authenticity. If an archive expires, put a matching copy in the indicated directory before running `scripts/fixtures.sh`.

## Transaction and stake comparison

Use the toolchain and native dependencies above. The instructions below use independent directories to avoid mixing snapshot formats. The fixture script refuses to overwrite an existing database. The analyser can delete unreadable snapshots. Only run it on the disposable copies. Allow about 3 GB for the downloaded archives, another 7 GB for the two partial databases and additional space for builds, trace files and swap.

```sh
scripts/build.sh .work/pair pair
scripts/fixtures.sh .work/pair pair
python3 scripts/pair_input.py .work/pair/db .work/pair/check/db .work/pair/runs
python3 scripts/pair_bench.py .work/pair/commitment-pair .work/pair/runs
python3 scripts/replay.py .work/pair/db-analyser .work/pair --modes pair-both pair-off pair-tx pair-stake
python3 scripts/pair_report.py .work/pair/runs .work/pair/report
python3 -m unittest discover -s scripts
```

The pair profile pins the [ledger experiment](https://github.com/jtranq/cardano-ledger/tree/ea75106906023027ca5a15cee87ac2d133967891/experimental/commitments) and the [Consensus 4.1 replay adapter](https://github.com/jtranq/ouroboros-consensus/tree/c062c2ee68624a6302ebd224c1a244177267d5c0). The earlier snapshot requires the four-field Shelley ledger state decoder. The two checkpoint archives are `mainnet-e672-i9502` and `mainnet-e674-i9537` from the [Mithril mainnet storage bucket](https://storage.googleapis.com/cdn.aggregator.release-mainnet.api.mithril.network/cardano-database/). The replay starts at slot `205199980` and uses immutable chunks from `09498` through `09548`. The [input manifest](pair.sha256) pins both ancillary files, the chunks and both mainnet configurations. Consensus 4.1 uses the flat configuration from node 11.1.0. Consensus 5.5 uses the 11.2.4 configuration. If a URL expires, supply the matching file under `downloads/` before running the fixture script.

The Python reader uses the exact transaction body bytes and decodes only the needed snapshot fields. It compares the set snapshot to the active pool distribution and checks the total. It takes the following epoch's weights from the mark snapshot. The later checkpoint is an independent input to this reference calculation. The longer ledger replay only loads the first checkpoint.

The isolated reader takes a trusted binary trace with prefix `CCP1`, 32-bit network magic and 32-bit epoch count. Each epoch record carries the epoch and total as 64-bit values, a 32-bit count and sorted pairs of 28-byte pool IDs and 64-bit amounts. Block records follow until EOF. Each has a 64-bit slot and epoch, 32-bit transaction count and ordered 32-byte IDs. All integers are unsigned big-endian. To measure just these inputs use the first four commands and add `--trace-only` to the report command.

To repeat the independent check on the last 13,535 blocks, build the [5.5 adapter](https://github.com/jtranq/ouroboros-consensus/tree/b37109df4831b4841c149f1fedf0a296e5cc2faa) in a separate checkout. Start it from slot `205977556`. The report checks its roots against the same reference when the optional file is present.

```sh
scripts/build.sh .work/pair-check pair-check
python3 scripts/replay.py .work/pair-check/db-analyser .work/pair/check --output .work/pair/runs --modes pair-check
python3 scripts/pair_report.py .work/pair/runs .work/pair/report
```

Compare the trace and reference SHA-256 digests, epoch roots and example block roots in the generated `summary.json` with the [published report](results/pair/summary.json). Timing and memory will vary. The current [Consensus 6 adapter](https://github.com/jtranq/ouroboros-consensus/tree/bcd9171cc7e525ddbbb748e5929921270ee15f99) was build-checked separately.

## Replay and check

```sh
/usr/bin/time -l .work/commitment-index .work/db/ledger/205977556/tables +RTS -T -s -A32m -RTS
python scripts/buckets.py .work/db/ledger/205977556/tables
python scripts/replay.py .work/db-analyser .work --modes audit baseline combined
python scripts/transactions.py .work/db/immutable --compare .work/runs/audit.roots.csv
python scripts/stake.py .work/db/ledger/205977556/state --compare .work/runs/audit.roots.csv
python scripts/report.py .work/runs .work/report
```

Use `/usr/bin/time -v` on Linux. The first two commands independently compute the snapshot UTxO root. The three modes run sequentially. The replay driver asks the analyser to start at slot `206226640`. The expected warning about the missing snapshot at that exact slot means the analyser will reapply blocks from the older snapshot. It then measures 1,024 fully applied blocks in one pass.

For each block the analyser records the existing ledger timings, then times the three components and the combined digest before pushing the ledger state. The runtime settings are `-N1 -T -s -A64m -F2 -xn`. Startup, the initial index, audit checks, index export and final scan are outside the component timers. The ledger and commitment timers share a process and a garbage collector.

The audit compares cached stake to fresh stake on every block. It keeps the previous tree for a sample block, reapplies the net change, exports the final index and checks the final root against a full scan of the ledger tables. This rollback check covers the commitment index. It does not exercise a node chain switch.

The report recomputes the digest at every slot. It compares the combined and audit traces and checks the three sample claims. The two optional Python checks independently derive transaction and active stake roots from the original block and snapshot bytes. Files ending in `.csv.gz` contain the raw traces. The ledger timings are tab-separated microseconds. The commitment traces use comma-separated nanoseconds.

For independent process runs add `--modes baseline transactions utxo stake combined` to the replay command. Each process starts from the same downloaded checkpoint. The `baseline` run disables the hook. Compare process logs for total time and memory. The timings in the ledger CSV exclude the hook in every mode. Use `--output` to select a fresh results directory.

## Check the published proof

Use the root from the matching slot in the replay trace. This tests consistency with replay. A real client would need an independent authenticated source for that root.

```sh
root=2f623c6390784db86a6af953b012319bec51f3b6d66702b5829d640984336fa3
python scripts/verify.py results/example.json --root "$root"
python scripts/test_verify.py
python scripts/proof_cost.py results/example.json --root "$root"
```

## Compare UTxO indexes

Use the same configuration and fixture as above. Keep the original build intact. Use a second directory for the [updated ledger package](https://github.com/jtranq/cardano-ledger/tree/a375d8923e56546cf3e84c4f1dc19b35272509fd/experimental/commitments), the [control](https://github.com/jtranq/cardano-ledger/tree/857c0d77adedaa9fb4f44b39489dcc0b877b42f7/experimental/commitments) and the [release adapter](https://github.com/jtranq/ouroboros-consensus/tree/136c1d6a1373d41c01db97896c536a61914b2cee). The [newer consensus branch](https://github.com/jtranq/ouroboros-consensus/tree/d9524bb0d198fc08dcb1d0ad63ac13c2964171a8) also supports trace capture. It uses a different snapshot format.

```sh
scripts/build.sh .work/updates updates
python3 scripts/replay.py .work/updates/db-analyser .work --modes trace combined --output .work/measurements
python3 scripts/updates.py .work/updates .work .work/measurements --combined .work/measurements
```

The trace run applies 13,535 blocks starting immediately after slot `205977556`. The combined run is separate. It starts measuring after slot `206226640` and uses the packed in-memory index. The comparison checks the SHA-256 digest of the 38 MB trace before replay. It also compares the measured slots and change counts with the original audit.

The standalone runs use GHC 9.6.7, `-O2`, `cardano-crypto-class-2.6.0.0` and `+RTS -T -s -A32m`. The analyser uses its release plan with `cardano-crypto-class-2.6.0.1`. The reference contains the original index code with the timing harness added. Each executable loads the snapshot once, advances through 12,511 blocks and reuses that root for five passes. Trace decoding, warmup, CSV writing and explicit collections between passes are outside the update timers. The updated executable also runs a sixth untimed pass to measure memory before flush. The file-backed variants need about 1.6 GB of temporary disk space each and run sequentially.

Inspect `.work/measurements/report/summary.json`. To repeat the checks on existing results add `--report-only` to the last command. Omit `combined` from the replay modes and the `--combined` argument to measure only the standalone indexes. These commands never write the published results.

## Replay with compaction and recovery

Use the same mainnet fixture and a POSIX machine. The `storage` profile builds the [checkpoint implementation](https://github.com/jtranq/cardano-ledger/tree/3ef3f4cdfd0f52208d2363b839cd540194f9f859/experimental/commitments) and the [release-compatible analyser](https://github.com/jtranq/ouroboros-consensus/tree/0f2f84b03d215f72a69bce1e6c2a31d957f57e72). Keep the earlier builds in their original directories. Allow 5 GB of additional space for the two stores and traces, plus build files and any swap. Use a fresh local run directory. The stores retain their final checkpoints.

```sh
scripts/build.sh .work/storage storage
runs=.work/storage-runs
binary=.work/storage/db-analyser
python3 scripts/replay.py "$binary" .work --modes trace --output "$runs"
python3 scripts/check_roots.py .work "$runs"
python3 scripts/replay.py "$binary" .work --modes persistent control resume incremental restart --output "$runs"
python3 scripts/storage.py "$runs"
python3 -m unittest discover -s scripts
```

The trace uses the same pinned net changes as the earlier index comparison. If you already have `.work/measurements/deltas.bin`, create the run directory and copy that file into it in place of running `--modes trace`. The Python implementation checks the trace digest, reads the packed ledger snapshot, builds its own tree and applies all 322,776 changes. Run it separately from the timing runs to avoid competition for RAM.

The two long runs enable synchronous and incremental compaction respectively. The control leaves the feature disabled. The `resume` and `restart` runs reopen the previous checkpoint from each store and replay the last interval. They take the expected root from the corresponding experiment log. This tests restart consistency. A real consumer would need to authenticate that value independently. An incorrect root, block hash, network or slot prevents recovery.

The report under `$runs/report` checks every UTxO root against the independent implementation. It also checks the combined hashes, the last 1,024 blocks against the published audit and every replayed block against the original run. Checkpoints must agree across both strategies. The analyser still needs a ledger snapshot and immutable blocks on restart. The benchmark does not run a block producer or measure network synchronization.
