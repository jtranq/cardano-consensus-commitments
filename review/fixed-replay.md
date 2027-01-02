# Replaying identical signed private blocks

The [mixed-node trials](upstream.md#offline-mixed-node-traffic-audit) exposed a confounder. Two producers given the same transfers chose different slots and packed the transfers differently. To compare two implementations of the same v2 rule, start each binary with identical genesis inputs and exactly the same signed blocks. This removes transaction packing, leader schedule and chain order as sources of differences within a pair. The resulting measurement covers local reconstruction and validation. It cannot measure live forging, network synchronization, fork choice under competing branches or settlement.

## Workloads

| Source | Initial Shelley outputs | Slot, ms | Signed field | Purpose |
| --- | ---: | ---: | --- | --- |
| [Original producer](../results/qualification/forecast/interop/honest.cbor.zst) | 150,000 | 5 | v2 | Replay a chain from the release candidate |
| [Streaming producer](../results/qualification/forecast/interop/stream.cbor.zst) | 150,000 | 5 | v2 | Replay a chain from the optional patch |
| [Combined trial](combined.md) | 10,734,520 | 10 | v2 | Reuse the original full-size producer and relay history |
| [Stock control](../results/qualification/stock-pair/summary.json) | 10,734,520 | 10 | Absent | Test the replay procedure independently on 11.2.4 |

Each workload covers 1,033 blocks across four Conway epochs with 8,919 transactions, 2,230 Plutus V2 spends and 2,875 registered pools. The two v2 binaries can process identical signed blocks. The unmodified release needs its own chain. Do not treat a timing difference between the stock control and a signed run as the CIP's incremental cost.

## Reconstructing the environment

The [input driver](../readiness/fixed_inputs.py) checks both copies of the blocks, the source binary, parent links, counts and original tip. It restores the archived Shelley template, regenerates the entire funds file and verifies both hashes. Each pair uses a single configuration. The replacement Byron file, Alonzo, Conway and Dijkstra inputs under [readiness/fixed](../readiness/fixed) were generated with the same 11.2.4 CLI distribution as the original trials. They contain only public genesis data. The two smaller trials preserved the original node settings. All four recorded genesis hashes from Shelley onward must match.

**Byron limitation.** The original Byron genesis files were not in the public trial records. A newly generated public Byron delegation certificate and balance address are shared by the replay processes. The driver adjusts start time and slot duration per chain. The template contains one bootstrap balance of 3,000 ada. Every hard fork through Conway is configured at epoch zero. This gives reproducible inputs within each replay comparison. Matching the retained signed tip and final pool snapshot cannot establish equality of every historical ledger entry with the original live run.

## Control preflight

On 2 January 2027 the local stock release opened a fresh volatile database containing the complete unmodified control chain. The node reported replay from genesis, one ledger push per signed block, a single valid candidate at slot 54,199 and the original tip at block number 1,032. The full final stake snapshot matched. A separate stock process given the original producer's v2 block file reported an empty volatile store and selected no blocks. This checks an incompatible codec. It does not establish a typed commitment rejection by a v2 validator.

Run `python3 readiness/fixed_inputs.py` offline with the repository dependencies installed. This checks the [retained full-size traffic](../results/qualification/fixed/full.cbor.zst) against its [source receipt](../results/qualification/fixed/source.json), regenerates the funds and reproduces the [combined trial's full-size report](../results/qualification/combined.json) from the two nodes' histories. The [recovery job](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53324599873/job/165140945234) checked the original ZIP by ID and digest before repacking the same 22,000,572 bytes of public CBOR with Zstandard. While the Actions ZIP is still available, `python3 readiness/fixed_inputs.py --retrieve new-network` repeats that recovery with GitHub CLI. Compare the decompressed CBOR digest across compressors.

The stock process wrote a snapshot at slot 14,277 before clean shutdown. The next process reopened it, replayed the immutable prefix to slot 14,344 and selected a 700-block suffix from volatile storage. Both reported the archived final stake view and tip. The [public event records](../results/qualification/fixed/stock.cbor.zst) retain the block references, wall clock readings and process observations. The first control measured to socket creation, the second to the tip query. The two endpoints differ and the node still reads genesis files on a restart. No startup speedup can be inferred.

| Control on the development host | Time to socket, s | Time to tip query, s | Initial chain selection, s | Pushes | Peak RSS, KiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Empty ledger | 229.595 | — | 5.732 | 1,033 | 7,641,840 |
| Reopened | — | 181.496 | 3.036 | 700 | 7,436,380 |

An initial attempt to repeat both stock processes with event logging failed the check for a unique final `ClosedDB` log record. Its temporary directory was gone when the error surfaced. The cause is unknown. That attempt provides no valid timing pair. Five shorter startup checks then returned exit code zero and matched the [Consensus clean marker lifecycle](https://github.com/IntersectMBO/ouroboros-consensus/blob/88ae3dbc203891130b77247d9efd0f5606da1533/ouroboros-consensus-diffusion/src/ouroboros-consensus-diffusion/Ouroboros/Consensus/Node/Recovery.hs#L74-L147).

A second fresh stock process reproduced the state, tables and metadata digests at slot 14,277. Its [reopened process](../results/qualification/fixed/stock-incomplete.cbor.zst) restored that snapshot and selected the expected 700 blocks. This trace ends after the shutdown request and immutable database close. The clean marker existed, but the final ChainDB event and process status were missing. The tests reject this record.

New runs require a matching tip query before and after the stake query, process exit code zero and the correct `db/clean` marker before startup, during operation and after shutdown. The marker by itself cannot prove successful exit. Report the presence of the final log event separately. Reject any conflicting or duplicate close. The original stock traces lack these new process checks and still require a unique matching closed tip.

The [next stock restart](../results/qualification/fixed/stock-retry.cbor.zst) passed every new check on the same snapshot. Both tip queries matched, the node exited successfully and the final close event was present. Its 700-block initial selection took 3.719 seconds. These local retries do not count as pairs.

## V2 comparison plan

Use the [candidate workflow](../.github/workflows/candidate.yml) with `fixed_replay`, or build with the same pinned tools and paths as the combined job. The [driver](../readiness/fixed_replay.py) requires exact node, patch, checker, CLI, compiler plan and original diagnostic identities. Run from the repository root with dependencies installed. The original and patched binaries are named `honest` and `stream` in the build directory. The instrumented copies have separate hashes.

```sh
python3 readiness/fixed_replay.py --stock-control
python3 readiness/fixed_replay.py --repeat-control "$CLI" "$STOCK_NODE"
V2_LATE_CONTROLS=true bash devnet/build.sh "$V2" v2 --negative
bash readiness/fixed-observer.sh "$V2"
bash readiness/forecast/stream.sh "$V2"
bash readiness/node-clock.sh "$V2" v2 stream
python3 readiness/fixed_replay.py new-replay --run "$V2" "$CLI" "$STOCK_NODE"
python3 readiness/fixed_replay.py new-replay
```

The [first attempt](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53328079239/job/165151989297) matched both uninstrumented builds, then failed the original calibration binary digest check before collecting a single sample. The build had relinked the streaming producer and lifecycle checker in the same Cabal directory before applying the timing patch. The [revised builder](../readiness/fixed-observer.sh) links the original instrumented node directly after the initial build and restores the saved Cabal tree for the ordinary streaming build. Both paths retain the previous binary and plan requirements. The first attempt did not log the differing binary digest, so its exact cause remains unconfirmed.

Each cold process sees an empty ledger directory, no peers and one volatile file containing the original signed blocks in order. The node runs with two capabilities and a 10,000 MiB heap limit. The two implementations use the same files. The trial checks the starting point, every push reference, selected tip, shutdown and all fields of the final stake snapshot. A database transfer includes the immutable and volatile stores and ledger directory. The second process must restore the recorded snapshot on the exact chain, with matching state, tables and metadata file digests at handoff. Selecting the same tip after falling back to genesis would fail.

Each chain gets eight fresh processes in this order, reversing original and streaming for the chain from the streaming producer.

1. Original, streaming.
2. Instrumented streaming, instrumented original.
3. Instrumented original, instrumented streaming.
4. Streaming, original.

Only on the full-size workload, reopen each of the first two closed databases immediately with the other uninstrumented executable. These two transfers have a shorter validation suffix. Keep them separate from the 24 cold observations. Repetition and reversed order help expose drift, but repeated observations on the same host share hardware and operating system caches.

**Measurement sites.** Record elapsed time to the socket and the tip query using a monotonic clock in the driver. Process peak RSS comes from `wait4`. GHC allocation, bytes copied and maximum sampled residency include startup, queries and shutdown. Wall-clock events bracket initial selection and the complete batch from first push to final validation. The [monotonic overlay](node-clocks.md#diagnostic-clock-sites) measures each resolved block inside the fork switch. Require one successful `ApplyRef` observation per block, matched by slot and hash, and reject every reapplication or overlap. Retain the complete sample, all collections and the first block of each new epoch. Check results with and without instrumentation separately.

The p99 is the 1,023rd ordered duration in a run of 1,033, eleventh from the slow end. Report all eleven slowest blocks, all three epoch changes and the first blocks strictly after the [reward threshold](node-clocks.md#moving-the-reward-threshold) at offset 5,658. The shorter histories end before this threshold in epoch three. No block is removed from the distribution. Rank ties follow chain order.

The CIP performance limits concern the one-sided confidence bound on the median paired increase relative to upstream. This single-host study compares two v2 implementations. The controls above supply no qualifying pair.
