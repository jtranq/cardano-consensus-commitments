# A native checkpoint across three mainnet epoch transitions

The [input scan](../results/qualification/window-674.json) starts after slot 205977556 in epoch 674. It follows 55,547 original Conway blocks containing 316,534 transactions and 371,780,857 block bytes. The last block supplies the first active distribution of epoch 677, so the forecast for the last complete epoch can be checked.

| Epoch | Coverage | Blocks | Transactions | Distinct issuers |
| --- | --- | ---: | ---: | ---: |
| 674 | After checkpoint | 13,023 | 63,569 | 866 |
| 675 | Complete | 21,336 | 142,463 | 937 |
| 676 | Complete | 21,187 | 110,491 | 922 |
| 677 | First block | 1 | 11 | 1 |

This diagnostic exercises the [full validation replay](qualification.md#full-validation-replay) on data outside epochs 640–669. The latter still require a continuous native replay. The public archive supplies bytes. The SHA-256 pins identify a reproducible starting state and do not authenticate that state. Each historical header has the original ten fields. Its signature covers no v2 digest. A match here gives no chain selection, settlement or public activation result.

## Upstream control

The control uses the Linux amd64 release of cardano-node 11.2.4. The [control record](../results/qualification/stock-674.json) includes the executable hash, command, host observations and ledger statistics. A preliminary run with chunks 09535–09554 completed 13,535 blocks in 226.45 seconds with a peak RSS of 9,805,024 KiB. It reached slot 206246905. A second run started from the original checkpoint with complete chunks through 09588. Both used the in-memory backend, one capability and an 11,000 MiB heap limit.

The full control completed in 635.531 seconds with 9,803,544 KiB peak RSS. Its 55,547 CSV observations matched the independent scan through slot 207100820, including every transaction count. The first 13,535 deterministic rows matched the preliminary run. The analyser reported 324,137,530 transaction bytes and 53,915,740,208,741 execution steps. The ImmutableDB tip in the log is later than the measured tip because the final chunk contains more than one block.

For each CSV row the [reader](../readiness/v2_window.py) checks slot, gap, block bytes and transaction count against the original immutable blocks. The comparison with upstream also hashes transaction bytes and execution steps. The SHA-256 input for each row is six unsigned big-endian 64-bit integers in that order. Timing, GC and allocation columns vary between runs. The raw CSV hash identifies the original measurement only.

## Candidate checks

The [candidate workflow](../.github/workflows/candidate.yml) accepts the optional `mainnet_window` input. It builds the v2 node and runs the private suite before the mainnet diagnostic. The checker requires the node, analyser, both build plans and link-time input receipts from the [combined private trial](combined.md). The analyser adds a diagnostic observer to the candidate logic. Its wall time and memory include instrumentation and snapshot exports. They cannot establish the CIP performance bounds.

* Validate each original block in `LedgerApply` mode. Reject a missing checkpoint, an earlier fallback, reapplication, an incomplete run or a different starting hash.
* At the first observed block of each epoch, compare all active and forecast pool rows against sums from the serialized ledger credential snapshots. Check the initial roots and proof transcript against the [separate checkpoint audit](../results/qualification/ledger-674.json). Check that each exported forecast snapshot reappears byte for byte as the next active snapshot.
* For every block, match its issuer and VRF key to positive active stake. Compute the transaction trie and verify all transaction paths with both Python implementations under that block's calculated digest. Compare the complete digest against the Haskell observer.
* Check seven invalid cases per pool opening and five per transaction path. Counts are cases per verifier. Every case must fail in both verifiers.

## First hosted attempt

The [first attempt](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53237240484/job/164863999811) at `2df1963` completed the private trial and activation steps. It failed the cross-run identity check before calling the analyser on mainnet. The node, both plans, oracle, codec and commitment module hashes matched the combined trial. The analyser SHA-256 was `ea948d5e645aecaf9c75d8ac386220a44c75e10e94834c66c47a187c1271cd32`, while the combined trial recorded `ebc365685afd6d2a5b85211d78e52f9586711ae21260daa8dc00a4e90309a699`. The analyser link receipt changed accordingly.

That attempt omitted the two delayed fault builds before linking the analyser. The retry builds them in the same order as the combined job and prints both link receipts. The reason for the binary difference is unproven. The identity check still requires exact equality. The first attempt contributes no mainnet candidate observations.

The [retry](replay-evidence.md) recovered the exact earlier node and analyser. It validated all 55,547 blocks, reproduced the stock observation hash, checked 22,456 pool openings and 316,534 transaction paths, then repeated the independent checks after downloading the archive. The first two exported credential snapshots also matched the byte hashes of the separate checkpoint audit.

## Reproduction

Use Linux with Python 3.11, the [Python dependencies](../requirements.txt), zstd, curl and GNU tar. Use a new work directory for each restore. The [original pins](../fixtures.sha256) and [additional 34 chunk pins](../readiness/window-674.sha256) cover the six configuration files, the ancillary archive and all 54 immutable archives. Only the selected ledger directory is extracted from the ancillary archive. The incomplete chunk in that archive is excluded.

To reproduce the upstream control without compiling Haskell, set `NODE` to a checkout of IntersectMBO/cardano-node at `206291115de9cc2c6661827e60748468062f421b`. The directory passed to `--build` must contain that checkout as `node/`. Alternatively, replace `--build "$BUILD"` on the prepare command with `--cache "$CACHE"` for a complete offline cache containing `config/` and `downloads/` with the pinned paths.

```sh
work=$(mktemp -d)
BUILD="$work/build"
mkdir "$BUILD"
ln -s "$NODE" "$BUILD/node"
gh release download 11.2.4 -R IntersectMBO/cardano-node \
  -p cardano-node-11.2.4-linux-amd64.tar.gz -O "$work/tools.tgz"
echo "fb69ec27ecf7ccaa9b44cdc0d4b3cc1e1a97898947b649a451faa9cd48ed5540  $work/tools.tgz" | sha256sum -c -
tar xzf "$work/tools.tgz" -C "$work" ./bin/db-analyser
python3 readiness/v2_window.py "$work/input" --prepare --build "$BUILD"
"$work/bin/db-analyser" --config "$work/input/config/mainnet-config.json" \
  --db "$work/input/db" --in-mem --num-blocks-to-process 55547 \
  --benchmark-ledger-ops --out-file "$work/ledger.csv" --analyse-from 205977556 \
  +RTS -N1 -T -s -A32m -M11000m -RTS
python3 readiness/v2_window.py "$work/input" --stock-csv "$work/ledger.csv"
python3 readiness/v2_window.py "$work/input" --paths
```

The `--paths` pass checks both Python verifiers with an artificial test domain, independent of any ledger. Both verifiers checked 316,534 openings and rejected 1,582,670 changed cases each. The comparison hashes the ordered 32-byte transaction roots, including the root of every empty block. The candidate repeats the path checks with each block's mainnet magic, slot, epoch and computed election root.

With a cache, use its `config/mainnet-config.json` in the analyser command. For the candidate set `V2_LATE_CONTROLS=true` for the build command in the [private build procedure](activation.md#candidate-and-negative-controls) to produce `$BUILD` and `$SUITE` (the path to its `suite.json`). The diagnostic uses a new directory. Preserve the printed SHA-256 independently as `$PIN`. To check a downloaded copy, set `$COPY` to the directory containing `window.json`, `analyser.log`, `ledger.csv`, `roots.bin` and `roots.bin.ledger`.

```sh
python3 -u readiness/v2_window.py "$work/trial" --run --build "$BUILD" --suite "$SUITE"
python3 -u readiness/v2_window.py "$work/trial" --recheck "$COPY" --pin "$PIN" \
  --build "$BUILD" --suite "$SUITE"
```

The workflow requests seven days of retention for the diagnostic files. The recheck reuses the original database, build and private suite. It recomputes the independent report from the downloaded traces. Repeating native execution requires a new run. Repeating the private suite will generally change its signed chain and report hash.
