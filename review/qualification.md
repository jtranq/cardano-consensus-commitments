# V2 release qualification

**Keep v2 experimental.** This report tracks [CIP revision 26c37f6](https://github.com/jtranq/CIPs/blob/26c37f632f3a3dfa7603d92e3478ca5e2be4ab85/CIP-consensus-commitments/README.md#acceptance-criteria). The subject is the full-node reference implementation. Praos client timings cannot satisfy full-node acceptance limits. The CIP's stake adoption and activation requirement is a separate ecosystem decision.

## Candidate identity

The producer and validator use the [v2 sources](https://github.com/jtranq/cardano-consensus-commitments/tree/e3b8ea3d56f08d137bf6b492fcd2db541cfb070a/devnet). New test executables and the diagnostic analyser are built separately. The [build script](../devnet/build.sh) selects node `206291115de9cc2c6661827e60748468062f421b`, ledger `3dda9d90611784ff3db012c375a184f548c2d898` and consensus `0321b5ae88ea871e315998efb657fd3ceed42585`. The [commitment overlay](../devnet/v2/Commitment.hs) has SHA-256 `f6713f56e39358573961ee1f349ac0863e3b05a014a2775679fd3f4e12a21dad`. The signed header still grows by 34 bytes. Activation remains private on magic 20261228. Pin both optimized binaries, Cabal plans, hardware, configuration and raw observations before collecting qualification pairs. A change to the producer or validator invalidates the combined qualification set.

| Technical criterion | Evidence and remaining work |
| --- | --- |
| Roots, openings and rejection | [Independent comparison](../results/qualification/independent.json) below, [signed private trial](../results/readiness/v2/summary.json) and [checkpoint checks](praos.md). See also [historical promotions](#historical-promotions). Agreement is limited to these corpora. |
| Full ledger, epochs 640–669 | Open. The older 638,103-block v1 measurement used a different node and omitted forecast derivation. Header-only replay is insufficient. |
| Sustained multi-node load and faults | Open. The private v2 trial covers signed negative controls and a live switch between competing Plutus branches, including rollback and restart. It does not cover sustained mainnet-scale UTxOs and scripts with faults. |
| Performance | Open. Require strict one-sided 95% upper bounds against upstream for each workload and hardware class. Limits are 1% added sync time, 2% added peak RSS and 1 ms each for forging and validation p99. No v2 production pair has been accepted here. See the [preregistration and statistical method](statistics.md). |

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

## Historical promotions

[Ten additional mainnet states](../results/qualification/handoffs.json) cover the tips of epochs 647–649 and 664–670. Two complete passes over pinned state files gave the same proof transcripts. The reference walker reads pool summaries. The second implementation sums all delegated credential balances and checks eligibility, VRF keys, pool summaries, fractions and `nesPd`. They share a CBOR walker for locating the snapshot fields in these ten inputs. The epoch 639 decoder above uses separate pinned offsets.

Across 26,060,934 credential rows, including repeated snapshots, both implementations agreed on 56,475 binary openings and 395,325 malformed cases. Every one of the eight adjacent epoch pairs promoted exactly the preceding forecast. This includes epoch 669's final forecast for all 2,815 pools in epoch 670. No comparison crosses the gap in the external archive.

Two pools changed VRF registration between current and forecast. Each 409-byte binary opening authenticated the new key and both verifiers rejected the previous key against the same forecast amount and path. Those lengths exclude the two additional 32-byte digests. The retained proof fixtures use a synthetic empty transaction trie at the recorded slot. They carry no mainnet signature.

| Transition | Pool ID prefix | Previous VRF hash prefix | New VRF hash prefix | Forecast lovelace |
| --- | --- | --- | --- | ---: |
| 647 to 648 | `b5dccc08f211` | `7b5662ed411b` | `c350b0c0811b` | 1,252,857,177,449 |
| 669 to 670 | `30b950b3afb5` | `a5726d71bf36` | `a0d7b2b715c6` | 3,909,342,013,474 |

The first command rechecks both rotation fixtures and promotion records. The second downloads the ten archive prefixes with curl and recomputes every credential sum, root and opening. The [driver](../scripts/audit_handoffs.py) reads one state at a time and closes the stream before the separate ledger tables. Allow several gigabytes of transfer. Preserve exact unsigned lovelace integers when reading JSON. Converting totals through floating point rounded some values in a preliminary export. We repeated every download and preserved the integer output directly. The initial HTTP client returned 403 and curl succeeded.

```sh
python3 scripts/audit_handoffs.py
python3 scripts/audit_handoffs.py --fetch
```

The results support the CIP's snapshot-specific key rule. Add these two rotations to the interoperability vectors and preserve the 34-byte extension. No header format change follows from this experiment. A matching snapshot sequence alone cannot establish that the intervening transaction and script rules were applied correctly.

## Registration and weight reconstruction

The [distributions](../results/qualification/distributions.json) are a second input for checking a future native replay. All 30 current roots were reconstructed from archived pool amounts and registration events. The two Python tree algorithms agreed on 84,992 current-role paths, including repeated pools across epochs. At each available comparison the roots matched the independently decoded snapshot. For epochs 640–668 the forecast in this reconstruction is the next current root by construction. Epoch 669 uses the epoch 670 snapshot. These assignments cannot test whether the node actually promoted its cache.

The [reconstruction](../readiness/v2_history.py) checks the v1 weight archive against all 30 recorded stake roots. It seeds the VRF map with 2,875 eligible pools from the epoch 639 mark and the other 65 registrations from the same snapshot. Two of those 65 enter later active maps. The [certificate file](../results/qualification/registrations.json) covers epochs 638–669, including two epochs of preparation. Its rows contain slot, zero-based transaction position, pool ID and VRF key hash. The slot and transaction position are sufficient in this corpus because each transaction contains at most one pool registration. Ignore transactions marked script-invalid.

A first registration in epoch E can appear in the E+2 distribution. An update queued for a previously registered pool waits another boundary and can appear in E+3. The active pool map changed VRF keys for three continuing pool IDs, entering epochs 648, 651 and 657. The rotation into 670 is covered separately above. This reconstruction tracks previously seen IDs and takes membership from the historical weights. It does not implement retirement, re-registration after retirement or full certificate validation. Restrict this rule to these pinned inputs.

The [issuer index](../results/qualification/issuers.bin.gz) contains one big-endian unsigned 16-bit position per block in ascending pool ID order, reset each epoch. All 638,103 positions selected a positive amount. The per-epoch SHA-256 of consecutive pool ID and VRF hash pairs agreed with the pairs from the actual headers. Distinct issuers ranged from 903 to 972 per epoch. This checks registered identities only. It gives no additional VRF proof, leader threshold, KES or settlement guarantee.

```sh
python3 readiness/v2_history.py
python3 readiness/v2_history.py --state "$DB/ledger/191116786/state"
```

The first command checks the archived rows and issuer index. The second also checks the 65 extra entries against the complete SHA-256-pinned predecessor state. Use the credential-level comparison above to check the initial 2,875 entries. Recheck the registration and issuer transcripts against original block bytes before relying on an export.

## Adversarial encoding

The [comparison script](../scripts/check_independent.py) also gives each of 14 malformed transaction paths its own correctly rehashed anchor. This prevents a root mismatch from hiding a parser error. Both verifiers reject nonminimal and indefinite CBOR, surplus bytes, bad widths and nibbles, unary or malformed branches, empty extensions and extensions leading to leaves or other extensions. Positive syntax controls cover all unsigned CBOR width changes through the maximum 64-bit index. These are isolated path tests, with no claim that a block contains that many transactions.

## Integrated private result

The tested revision is [9c2aca1](https://github.com/jtranq/cardano-consensus-commitments/commit/9c2aca1c64dda6e5bb0adc613e6fb6123131295a). [Python review](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53039644392), [Haskell conformance](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53039644467) and [all four lifecycle jobs](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53039644422) passed together. The [retained v2 result](../results/qualification/private.json) copies the machine-readable notice from [job 164235799314](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53039644422/job/164235799314). The probe used the same honest binary for both branches. It checks state recovery after chain selection and makes no claim about settlement.

| Observation | Value |
| --- | ---: |
| Genesis outputs | 1,000 |
| Shared ancestor slot | 277 |
| Discarded branch, blocks including the prefix | 58 |
| Winning branch, blocks including the prefix | 701 |
| Rolled back blocks | 56 |
| Epoch boundaries crossed on rollback | 2 |
| Transactions and successful script spends per branch | 60 and 15 |
| Wrong script answers rejected | 2 |
| Stake difference in lovelace | 700,000,000 |
| Fresh immutable blocks validated through the first boundary | 323 |

The restored tip and full pool snapshot matched the winning branch. The analyser also rebuilt a native checkpoint at the last epoch-zero block. Its resumed digest and both distributions matched the fresh run byte for byte. Babbage to Conway and Conway to Dijkstra translation checks passed on the same build. The notice retains both sets of roots, tip hashes and the removed transaction ID. It does not contain the ephemeral chains, optimized build plans or hardware observations needed for production qualification. To retain those chains, run the [fork trial](#competing-forecasts) locally. New test keys change the exact slots, hashes and depth.

The build emitted a redundant-import warning and two non-exhaustive-pattern warnings. GitHub's check annotations identify only `.github` for the latter two. Their source and reachability remain unconfirmed. Resolve these warnings from full compiler logs before release. The cache action also emitted a Node.js runtime deprecation notice.

To compare the archived result with the original notice while GitHub retains it, run the following from the repository root with GitHub CLI and Python.

```sh
gh api repos/jtranq/cardano-consensus-commitments/check-runs/164235799314/annotations \
  --jq '.[] | select(.title == "V2 competing branches") | .message' \
  | python3 -c 'import json,sys
with open("results/qualification/private.json") as f:
    if json.load(f)["report"] != json.load(sys.stdin):
        raise SystemExit("different private trial")'
```

## Encoded header cost

The [wire measurements](../results/qualification/independent.json) re-encode all 21,444 epoch 640 headers byte for byte, then append a fixed-size placeholder digest to each original header body. Original lengths range from 857 to 865 bytes. Every extended encoding adds 34 bytes. Over the epoch that adds 729,096 bytes to 18,429,135 bytes of raw headers, or 3.96%. The signatures on the original headers would not authenticate the altered bytes.

Across the 638,103 blocks in the [historical window](../results/readiness/0-on.csv), one additional field per block projects to 21,695,502 bytes, or 0.385% of 5,637,384,934 original block bytes. Network protocols can transfer headers more than once. The projection excludes framing, retransmissions, forks, index growth and proof requests. It cannot establish the 1% synchronization limit.

## Era boundaries

The [lifecycle checker](../devnet/lifecycle/Main.hs) uses hard-fork test configurations to exercise Babbage to Conway and Conway to Dijkstra at slot 2400. Check an absent Babbage cache, a primed translation, fresh versus cached digests on the boundary, the disabled legacy and mainnet domains and a rebuilt Dijkstra cache. These are ledger translation probes against private genesis configurations. Activation still needs an agreed public era, codec and upgrade rehearsal.

## Competing forecasts

The [v2 fork trial](../readiness/election_fork.py) uses the same node as the signed rejection tests. It starts two producers from a common prefix. Both chains spend the same enterprise UTxO, one to a delegated address and one back to the enterprise wallet. They submit dependent payments and Plutus V2 transactions, including a wrong answer before a valid spend. The harness checks the exact transaction order, absence of script-invalid indices and all signed roots. Each branch's epoch-two go, set and mark supply its historical election sequence. Pool registrations stay fixed in this workload.

The stale-state control substitutes the competing distributions in every epoch-one and epoch-two header. A local sensitivity check on the archived trial also changed one stakeSet balance and its total by one lovelace. The original 130 headers passed and all 67 headers using the modified forecast or promoted root failed. The other 63 remained unchanged.

The [full-node CI job at 1fb6101](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53036998902/job/164227099277) passed. Each branch processed 60 transactions, including 15 Plutus V2 spends, from the first eight rows of the [traffic sample](../results/readiness/traffic.csv). Seven nonempty batches produced a 700,000,000 lovelace difference between the two active distributions. The producers rejected both wrong script answers. The losing node switched across two epoch boundaries and recovered the winning state after restart. The pinned analyser also validated a fresh copy of the winning immutable prefix through its first epoch transition. The exact depth depends on the test keys and slot schedule. The original job discarded its temporary archive, so the evidence here records the enforced assertions.

The live run requires a ChainDB fork-switch event, the exact winning tip, the full winning stake snapshot after adoption and after restart, and independent Haskell replay of both frozen branches from genesis. An accepted branch can still lose under Praos chain selection. This experiment supplies no settlement guarantee. Its default 1,000 outputs, eight traffic batches per branch and one script program exercise correctness at small scale. Keep this trial separate from sustained qualification.

After building the v2 profile with the pinned CLI, use a fresh directory. The full [election trial](../readiness/election_trial.py) also runs this check in candidate CI.

```sh
python3 readiness/election_fork.py "$BUILD" "$CLI" "$OUT"
```

Keep `initial.cbor.gz`, `fork.cbor.gz` and `summary.json` together. The first two files preserve genesis inputs, payments, snapshots and both chains. CI logs the outcome and discards the temporary files. A failed run cannot establish any production criterion.

## Full validation replay

[The replay driver](../readiness/v2_replay.py) uses the pinned DB Analyser with a [diagnostic observer](../readiness/v2-replay.patch). The build links the honest node before applying the diagnostic patch. It restores the consensus checkout on exit. Only the separate analyser writes the transcript. Its observer runs after successful header and ledger application and receives the original block and its ticked pre-application ledger view. The analyser refuses reapplication mode. The ordinary activation predicate still rejects extra fields on mainnet. The observer computes a hypothetical digest in the supplied network domain without feeding it to chain selection.

Each binary record starts with the big-endian 64-bit slot and epoch and 32-byte digest. The first record of each epoch additionally carries current then forecast, each encoded as a 64-bit count and denominator followed by sorted 28-byte pool IDs, 64-bit amounts and 32-byte VRF hashes. At a boundary, recompute from cold state and compare with the promoted cache. Independently reconstruct transaction IDs from original body bytes, rebuild both trees, require forecast continuity and match every digest. The historical check also pins the predecessor, all 30 epoch tips, slot and transaction-count transcript, total block counts and the independently reconstructed epoch 640 root. The epoch 670 snapshot independently checks the final forecast, even though full replay stops after epoch 669.

### Run on an admitted replay host

The archived state at slot 191116786 has the four-field Shelley layout (`82 02 84`) checked by the [snapshot walker](../scripts/stake.py). The [pinned decoder](https://github.com/jtranq/ouroboros-consensus/blob/0321b5ae88ea871e315998efb657fd3ceed42585/ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Ledger/Ledger.hs) calls `enforceSize "ShelleyLedgerState" 3` for version 2. That state file cannot be used directly as this analyser's starting snapshot. The discrepancy is in local disk serialization. It has no effect on the 34-byte header rule.

Use a disposable copy of the full mainnet ChainDB with immutable chunks **from genesis through epoch 669**, an empty ledger directory, and matching mainnet configuration and genesis files. Keep the original database untouched. The analyser can update database files. Build in a fresh directory on the same pinned toolchain. Use the repository's [dedicated Linux runner](../readiness/qualify.sh) with absolute paths, the unprivileged account and an unused pair of physical cores. The runner checks swap, CPU isolation, available memory and monitoring continuity.

```sh
bash devnet/build.sh "$BUILD" v2 --negative
"$PYTHON" readiness/v2_replay.py "$PREP" "$DB" --prepare "$BUILD" "$CONFIG"
sudo bash readiness/qualify.sh "$USER" "$CPUS" "$OUT" "$PYTHON" v2 "$DB" "$BUILD" "$CONFIG" "$PREP"
"$PYTHON" readiness/v2_replay.py "$OUT" "$DB"
```

The preparation command verifies the immutable predecessor and runs the pinned analyser from genesis with full ledger validation. Allow for the extra bootstrap cost. It requires a new native snapshot named `191116786_db-analyser` and hashes all its files, the log, executable and configuration. A partial snapshot at an earlier tip cannot satisfy the check. The analyser refuses fallback to reapplication from an older checkpoint. The monitored 30-epoch phase uses that exact snapshot. The final command independently rechecks an existing run. Keep the build plans, binaries, run receipt, host observations, ledger CSV, log, observer trace and summary. The observer adds exports and duplicate work. Its timings are unsuitable for measuring production overhead. The old epoch 639 state remains an independent reference for the first active root.

**Status**. The transcript reader matched a reconstruction from all 130 archived private headers and rejected truncation, extra data, a skipped record, a bad denominator, a changed pool ID and a changed digest. The live test compares a fresh private replay with one resumed from the last epoch-zero block. The first epoch-one digest and both complete pool tables must be byte-identical. The 30-epoch mainnet run remains outstanding. The available workspace has 16 GiB total memory against the replay protocol's 40 GiB available-memory minimum. Mainnet checkpoint preparation, replay and performance on production hardware remain unverified.
