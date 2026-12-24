# Signed transaction and stake commitments on a private network

A pool can sign an incorrect stake total. A node that checks only the signature will miss the error. In this experiment a validating node calculates the root from its own ledger state and the received block. **The validator rejected the first block both when the producer omitted the commitment and when it signed the wrong root.** It stayed at genesis in both cases.

This is a private Conway experiment. Cardano mainnet headers do not authenticate this commitment. The experiment changes block validity on the test network and must never be used to run a public node.

## What changes in the node

The [Praos header codec](https://github.com/jtranq/cardano-ledger/commit/4d36cc26f1bd9542db73623119b2f80476ee0d35) appends the [v1 root](PAIR.md) as the eleventh field of the signed header body. It adds **34 bytes per block** for a 32-byte BLAKE2b digest and its CBOR length prefix. The existing body hash and KES signature remain in place. The codec also reads the original ten-field form.

The [consensus rule](https://github.com/jtranq/ouroboros-consensus/commit/b534566f5cb636fba9852e0e12ad8f34114e3585) requires the field for Conway blocks on network magic `20261224`. It requires absence elsewhere. The producer uses the ordered transaction IDs and the active distribution after ticking to the block's slot. Each validator checks the same inputs during block application and reapplication. The digest binds the network, slot and epoch. A mismatch fails block validation with `InvalidCommitment`.

Each ledger version caches its active stake root. A new epoch clears the cache. Rollback restores the ancestor's version. Snapshot recovery derives the root again from the restored ledger. No extra database or persisted stake tree is needed for validation. A historical proof service would still need the underlying inputs.

An authenticated, settled header under this rule would let a light client verify a transaction ID or an active pool weight using the corresponding opening. A signature from a single producer cannot establish which chain the network accepted. A client still needs a way to authenticate headers. Neither subtree proves that an output is unspent or that a script succeeded.

## Private network results

The [failure and recovery tests](results/devnet/scenarios.json) used a stock producer with no commitment and a modified producer that signed a digest for the wrong network. The checker reconstructed the expected root in both cases. It also reconstructed the exact wrong digest in the second case. In a separate run a relay restarted at height 35, loaded a snapshot and reached the producer's chain at height 47.

Two producers then forked from a copy of the same closed database at slot 723. Both branches crossed slot 800. The shorter producer stopped after reaching slot 802 and restarted as a relay. It rolled back 22 blocks and followed the longer branch to slot 883. This exercised a switch across a boundary. Both branches inherited the same stake distribution. The [offline fork test](PAIR.md) covers different weights in the same epoch.

Across four runs the two relays received 384 payments in 469 blocks. The checker reproduced all 245 signed commitments. All 224 control headers had the original layout. The extension added 8,330 bytes to the enabled headers in total. At this encoding a million blocks would add 34 MB before indexes or transport framing.

| Elapsed time | Control median | Enabled median | Control p95 | Enabled p95 |
| --- | ---: | ---: | ---: | ---: |
| Forging | 143.5 µs | 154 µs | 328 µs | 377 µs |
| Producer adoption after forging | 1.621 ms | 1.579 ms | 4.264 ms | 4.056 ms |
| First relay after forging | 3.631 ms | 3.260 ms | 8.143 ms | 8.060 ms |
| Second relay after forging | 5.601 ms | 5.295 ms | 12.325 ms | 12.127 ms |

Median forging time rose by 10.5 µs across the pooled samples. In the first pair it fell by 8.5 µs. In the second it rose by 32 µs. For blocks containing payments the pooled medians were 149.5 µs and 158.5 µs. **Two pairs cannot isolate a stable forging cost or establish a propagation improvement.** The trials produced different numbers of blocks and the same host ran every node.

The two control producers used 1.636 and 1.635 CPU seconds for the entire run. Enabled producers used 1.672 and 1.654 CPU seconds. Maximum sampled live heap was 4.86 to 5.11 MB for control producers and 5.13 to 5.37 MB when enabled. Total GHC memory in use ranged from 45 to 59 MiB across all twelve processes. The heap cap does not bound total process memory. We did not measure process RSS.

See the [block timings](results/devnet/timings.csv), [summary by trial](results/devnet/summary.json) and [whole-process measurements](results/devnet/resources.csv). Allocation counts include temporary objects. Process statistics include startup, shutdown and any blocks beyond the measurement window.

The timed runs used one active pool. They cannot estimate the cost of rebuilding the full mainnet stake distribution on the first block of an epoch. The [51,770-block mainnet replay](PAIR.md) measures that larger workload offline. A deployment decision would need full-size stake sets, busy blocks and independent hosts with realistic network delays. It would also need a coordinated protocol upgrade and rules for nodes that only check headers.

## Workload

We ran the same modified `cardano-node` executable with the rule disabled on network `20261225` and enabled on `20261224`. Both use the same pool keys and signed transfers. They require separate Byron delegation certificates and have different start times. We ran control then enabled and reversed the order for the second pair. Each node process ran with two GHC capabilities and a 128 MiB heap limit on one Apple M5 with 16 GB of memory.

Each run uses a producer and two successive relays connected over loopback. The benchmark covers slots 0 through 239 with 200 ms slots, 100 slots per epoch and an active slot coefficient of 0.5. It submits 96 dependent payments in pairs. Each moves 100 ADA from an enterprise address to an address already delegated to the single pool. The audit checks that the change in active stake in epoch two equals the sum transferred in epoch zero.

The [independent checker](devnet/measure.py) reads the second relay's immutable and volatile blocks. It checks the parent chain, the exact transaction body hashes and their order. It rebuilds the transaction trie and stake tree with Python using the relay's `stakeSet` query for each epoch. It compares each extended header to that result and checks its encoded size. This cross-check still relies on the ledger for the pool weights.

Forging runs from `TraceForgingMempoolSnapshot` to `TraceForgedBlock`. Adoption runs from that event to the producer's `TraceAdoptedBlock`. Each relay measurement starts at the same forge event and ends at its own `ValidCandidate` for that hash. This includes scheduling, networking and validation. The second relay sees both hops. The checker fails if an event is missing. Percentiles use nearest rank.

## Check two headers without running a node

The [sample](results/devnet/boundary.json) contains adjacent signed headers at slots `199` and `201` from the first enabled trial. The earlier block contains two payments. The next is empty. Its active stake is 4,400 ADA higher because the ledger rotated the distribution at slot `200`. This increase corresponds to 44 payments in epoch zero.

With Python 3.11 and `cbor2` installed, run the following from the repository root.

```sh
python3 devnet/boundary.py results/devnet/boundary.json \
  --anchor e2287ba5bdcdb28f8c849ac046dba9b026dc89ed4d99565439f9cbadfc2a3ae9
```

The command checks the second header's hash, its link to the first header and both commitments from the full lists of IDs and pool weights. The anchor is the hash recorded by the producer at adoption. This is a test vector. The command does not verify KES, choose a chain or establish finality.

## Reproduce

Use the [native Haskell build prerequisites](REPRODUCE.md#build-and-acquire-the-fixture) plus Snappy. We used GHC 9.6.7, Cabal 3.12.1.0, Python 3.11.8 and `cbor2` 5.6.5. Put the stock `cardano-node` 11.2.4 and `cardano-cli` 11.7.0.0 from the [official release](https://github.com/IntersectMBO/cardano-node/releases/tag/11.2.4) on the path. Check the archive against the published SHA-256 sums. No mainnet data is needed.

Run from the repository root. Use a fresh build directory. The [build script](devnet/build.sh) pins four source checkouts. It runs the header and commitment tests. It also builds a separate incompatible producer that uses the wrong network identifier in the root calculation while retaining the correct network handshake and signing keys. The script restores the source afterward. Use only the named binaries below. The Cabal build directory last linked the negative test fixture.

```sh
build="$PWD/.work/header-test"
out="$PWD/.work/header-results"
bash devnet/build.sh "$build"
python3 -m unittest discover -s devnet
python3 devnet/scenarios.py "$build/honest" "$(command -v cardano-cli)" \
  "$(command -v cardano-node)" "$build/incompatible" "$out"
python3 devnet/benchmark.py "$build/honest" "$(command -v cardano-cli)" "$out"
```

The [Cabal project](devnet/cabal.project) relaxes the consensus package's upper bound on `network-mux` to resolve version `1.2.0.0` with this release. Both scripts generate fresh test keys and listen only on loopback. Pass `--work` with a short, unused path to retain databases and logs for inspection. Keep that directory private. Fresh keys change slot leadership, so block counts and timings vary.

To extract the same example from a fresh benchmark run, pass `--work /tmp/cc-run` to `benchmark.py` and run `python3 devnet/boundary.py "$out/boundary.json" --extract /tmp/cc-run/0-20261224`. Use the new hash printed by the command for that run.

To check a rebuilt node against the original chains, keep the trial directory and run the following command. It copies the block files without the ledger snapshots and requires replay from genesis.

```sh
python3 devnet/replay.py "$build/honest" "$(command -v cardano-cli)" /tmp/cc-run/[01]-2026122[45]
```

The validator binary had a different SHA-256 checksum on a second local build. We have not established bit-for-bit build reproducibility. The rebuilt validator reproduced all four tips and active distributions and rejected both incompatible producers. Replay covered 473 stored blocks including one catch-up block per trial outside the timing window.

## Optimized private network build

Run `bash devnet/build.sh "$PWD/.work/wan-build" root-only` in a fresh build directory to use the [optimized consensus fork](https://github.com/jtranq/ouroboros-consensus/commit/f0b2ba6905ef0bb30825745efe5f187d77b09e4a). Forging and validation compute the same transaction root without retaining paths for inclusion proofs. The original build remains available for reproducing the earlier experiments.
