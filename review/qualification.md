# V2 release qualification

**Keep v2 experimental.** This report tracks [CIP revision 26c37f6](https://github.com/jtranq/CIPs/blob/26c37f632f3a3dfa7603d92e3478ca5e2be4ab85/CIP-consensus-commitments/README.md#acceptance-criteria). The subject is the full-node reference implementation. Praos client timings cannot satisfy full-node acceptance limits. The CIP's stake adoption and activation requirement is a separate ecosystem decision.

## Candidate identity

Use the unchanged [v2 node source bundle](https://github.com/jtranq/cardano-consensus-commitments/tree/e3b8ea3d56f08d137bf6b492fcd2db541cfb070a/devnet). The [build script](../devnet/build.sh) selects node `206291115de9cc2c6661827e60748468062f421b`, ledger `3dda9d90611784ff3db012c375a184f548c2d898` and consensus `0321b5ae88ea871e315998efb657fd3ceed42585`. The [commitment overlay](../devnet/v2/Commitment.hs) has SHA-256 `f6713f56e39358573961ee1f349ac0863e3b05a014a2775679fd3f4e12a21dad`. The signed header still grows by 34 bytes. Activation remains private on magic 20261228. Pin both optimized binaries, Cabal plans, hardware, configuration and raw observations before collecting qualification pairs. A change to the producer or validator invalidates the combined qualification set.

| Technical criterion | Evidence and remaining work |
| --- | --- |
| Roots, openings and rejection | [Independent comparison](../results/qualification/independent.json) below, [signed private trial](../results/readiness/v2/summary.json) and [checkpoint checks](praos.md). Limited to the identified corpora. |
| Full ledger, epochs 640–669 | Open. The older 638,103-block v1 measurement used a different node and omitted forecast derivation. Header-only replay is insufficient. |
| Sustained multi-node load and faults | Open. The private v2 trial covers restart, a payment, two epoch boundaries and signed negative controls at small scale. It does not cover sustained mainnet-scale UTxOs and scripts with faults. |
| Performance | Open. Require strict one-sided 95% upper bounds against upstream for each workload and hardware class. Limits are 1% added sync time, 2% added peak RSS and 1 ms each for forging and validation p99. No v2 production pair has been accepted here. |

## Independent comparison

[An independent implementation](../scripts/independent_v2.py) uses no commitment, proof, snapshot or verifier functions from the reference. It scans both complete credential maps from the exact ledger state before slot 191116802, summing delegated lovelace by pool. It reads registration eligibility and VRF hashes from each snapshot separately. Pool summaries and the active distribution are consistency checks on the sums. Filtering solely by positive balances would drop 152 entries in each map. Keep registered snapshot entries with delegators even if the positive credential map has no balance for them.

| Input | Credential rows | Registered | Included | Total lovelace |
| --- | ---: | ---: | ---: | ---: |
| Set, current 639 | 1,318,231 | 2,940 | 2,873 | 21,649,084,080,832,161 |
| Mark, forecast 640 | 1,318,158 | 2,940 | 2,875 | 21,428,692,770,431,788 |

The recursive builder splits at the largest power of two below the subtree size. This produces the same unpadded tree as pairwise reduction. A separate verifier walks the index from the root downward. Both implementations agreed on both roots, the synthetic combined digest, 5,748 byte-identical binary paths and 40,236 invalid pool cases. The seven mutations per opening target role, truncation, surplus data, index, amount, VRF key and the final byte. The transcript hashes ordered pool IDs and proofs, current then forecast. Mainnet did not sign this root.

The second transaction builder first inserts full nibble keys into a tree, then compresses unary chains. Both implementations matched all 569 transaction openings and rejected 2,845 mutated cases, covering the predecessor block, empty blocks and CBOR index changes at 24 and 256. The comparison also recomputed all 130 original private signed roots using go, set and mark data, and found the same two signed invalid cases as the validators. The [comparison driver](../scripts/check_independent.py) shares block extraction and transaction IDs with the reference. This is independent commitment code in this project, not an external team's audit or an independent replay of the entire ledger.

### Reproduce

Install the repository requirements. The first command uses archived rows and runs as part of the Python archive check. The second command performs the credential-level check too. The decoder uses fixed locations only after verifying the SHA-256 of the complete 613,899,670-byte state file. It intentionally rejects other snapshots.

```sh
python3 scripts/check_independent.py
python3 scripts/check_independent.py --state "$DB/ledger/191116786/state"
```

To obtain just that input from the [Amaru archive](https://pub-b844360df4774bb092a2bb2043b888e5.r2.dev/mainnet/index.json) in a new work directory, use Bash, curl, tar and zstd.

```sh
set -eo pipefail
point=191116786.dc0ddf012ab72b81a89f2a4c2f8047e4bb829b2e49ad61e00eca10ff446c4f55
mkdir -p .work
work=$(mktemp -d .work/qualification.XXXXXXXX)
curl -fsSL "https://pub-b844360df4774bb092a2bb2043b888e5.r2.dev/mainnet/$point.tar.zst" \
  | zstd -dc | tar -xOf - "$point/state" > "$work/state"
python3 scripts/check_independent.py --state "$work/state"
```

The initial comparison exposed a test-harness representation difference between decoded CBOR arrays and Python tuples. After normalizing only the two-field container, the complete tables matched without changing any key, balance or digest. The data source supplies a reproducible test input and confers no chain authentication. No wire-format change is indicated by these checks.

## Competing forecasts

The [v2 fork trial](../readiness/election_fork.py) uses the same node as the signed rejection tests. It starts two producers from a common prefix. Both chains spend the same enterprise UTxO, one to a delegated address and one back to the enterprise wallet. They submit dependent payments and Plutus V2 transactions, including a wrong answer before a valid spend. The harness checks the exact transaction order, absence of script-invalid indices and all signed roots. Each branch's epoch-two go, set and mark supply its historical election sequence. Pool registrations stay fixed in this workload.

The stale-state control substitutes the competing distributions in every epoch-one and epoch-two header. A local sensitivity check on the archived trial also changed one stakeSet balance and its total by one lovelace. The original 130 headers passed and all 67 headers using the modified forecast or promoted root failed. The other 63 remained unchanged.

The live run requires a ChainDB fork-switch event, the exact winning tip, the full winning stake snapshot after adoption and after restart, and independent Haskell replay of both frozen branches from genesis. An accepted branch can still lose under Praos chain selection. This experiment supplies no settlement guarantee. Its default 1,000 outputs, eight traffic batches per branch and one script program exercise correctness at small scale. Keep this trial separate from sustained qualification.

After building the v2 profile with the pinned CLI, use a fresh directory. The full [election trial](../readiness/election_trial.py) also runs this check in candidate CI.

```sh
python3 readiness/election_fork.py "$BUILD" "$CLI" "$OUT"
```

Keep `initial.cbor.gz`, `fork.cbor.gz` and `summary.json` together. The first two files preserve genesis inputs, payments, snapshots and both chains. CI logs the outcome and discards the temporary files. A failed run cannot establish any production criterion.

## Full validation replay

[The replay driver](../readiness/v2_replay.py) uses the pinned DB Analyser with a [diagnostic observer](../readiness/v2-replay.patch). The build links the honest node before applying the diagnostic patch. It restores the consensus checkout on exit. Only the separate analyser writes the transcript. Its observer runs after successful header and ledger application and receives the original block and its ticked pre-application ledger view. The analyser refuses reapplication mode. The ordinary activation predicate still rejects extra fields on mainnet. The observer computes a hypothetical digest in the supplied network domain without feeding it to chain selection.

Each binary record starts with the big-endian 64-bit slot and epoch and 32-byte digest. The first record of each epoch additionally carries current then forecast, each encoded as a 64-bit count and denominator followed by sorted 28-byte pool IDs, 64-bit amounts and 32-byte VRF hashes. At a boundary, recompute from cold state and compare with the promoted cache. Independently reconstruct transaction IDs from original body bytes, rebuild both trees, require forecast continuity and match every digest. The historical check also pins the predecessor, all 30 epoch tips, slot and transaction-count transcript, total block counts and the independently reconstructed epoch 640 root. A final epoch 670 forecast cannot be checked for promotion without extending the window.

### Run on an admitted replay host

Use a disposable copy of the full mainnet ChainDB with immutable chunks covering the predecessor and epochs 640–669, the exact snapshot at slot 191116786 including tables and meta, and matching mainnet configuration and genesis files. The analyser can update database files. Build in a fresh directory on the same pinned toolchain. Use the repository's [dedicated Linux runner](../readiness/qualify.sh) with absolute paths, the unprivileged account and an unused pair of physical cores. The runner checks swap, CPU isolation, available memory and monitoring continuity.

```sh
bash devnet/build.sh "$BUILD" v2 --negative
sudo bash readiness/qualify.sh "$USER" "$CPUS" "$OUT" "$PYTHON" v2 "$DB" "$BUILD" "$CONFIG"
"$PYTHON" readiness/v2_replay.py "$OUT" "$DB"
```

The final command independently rechecks an existing run. Keep the build plans, binaries, run receipt, host observations, ledger CSV, log, observer trace and summary. The observer adds exports and duplicate work. Its timings are unsuitable for measuring production overhead. Do not substitute an older replay if the pinned analyser fails to load the snapshot. Rebuild an equivalent starting state with the pinned ledger and reconcile its identity before changing the state pin.

**Status**. The transcript reader matched a reconstruction from all 130 archived private headers and rejected truncation, extra data, a skipped record, a bad denominator, a changed pool ID and a changed digest. The live test uses a fresh private database containing only the immutable prefix of the longer fork through the first epoch transition. The 30-epoch mainnet run remains outstanding. The available workspace has 16 GiB total memory against the replay protocol's 40 GiB available-memory minimum. Snapshot compatibility and performance on production hardware remain unverified.
