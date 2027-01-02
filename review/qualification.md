# V2 release qualification

**Keep v2 experimental.** This report tracks [CIP revision c94cc2c](https://github.com/jtranq/CIPs/blob/c94cc2cb3f04ece726448f1cd6c7baefdd6e8dcc/CIP-consensus-commitments/README.md#acceptance-criteria). The subject is the full-node reference implementation. Praos client timings cannot satisfy full-node acceptance limits. The CIP's stake adoption and activation requirement is a separate ecosystem decision.

## Candidate identity

The current candidate starts from the [earlier v2 sources](https://github.com/jtranq/cardano-consensus-commitments/tree/e3b8ea3d56f08d137bf6b492fcd2db541cfb070a/devnet). New test executables and the diagnostic analyser are built separately. The [build script](../devnet/build.sh) selects node `206291115de9cc2c6661827e60748468062f421b`, ledger `3dda9d90611784ff3db012c375a184f548c2d898` and consensus `0321b5ae88ea871e315998efb657fd3ceed42585`. The [commitment overlay](../devnet/v2/Commitment.hs) has SHA-256 `f6713f56e39358573961ee1f349ac0863e3b05a014a2775679fd3f4e12a21dad`. The [v2 codec overlay](../devnet/v2/ledger.patch) pins the commitment field to its prescribed representation. The signed header still grows by 34 bytes. Activation remains private on magic 20261228. Pin both optimized binaries, Cabal plans, hardware, configuration and raw observations before collecting qualification pairs. A change to the producer or validator invalidates the combined qualification set.

The [combined private run](combined.md) uses the corrected decoder. After one failed archive lookup, a [separate job](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53232407980/job/164848310852) retrieved all five original archives and reproduced the private results. The codec change starts a new qualification set. Results on the earlier binary remain useful as controls. Do not count any prior node run toward this candidate's acceptance criteria. The [upstream patches](upstream.md) contain both build overlays. The [cache proof](cache.md) states the ledger assumptions needed for reusing the roots.

| Technical criterion | Evidence and remaining work |
| --- | --- |
| Signed validation and recovery | The [activation trial](activation.md#signed-candidate) covers 374 blocks, two era changes, a pre-activation restore and three signed rejections. |
| Independent distributions, proofs and rejections | [Independent comparison](#independent-comparison) and [historical promotions](#historical-promotions) cover 11 states, 62,223 pool openings and two VRF key rotations. The [epoch 674 fixture](#mainnet-epoch-674) adds a later snapshot codec. |
| Historical issuers and transactions | The forecast matched [every epoch 640 issuer](../results/benchmarks.md#historical-issuer-check). Both implementations checked [5,570,192 transaction paths](#historical-transaction-and-commitment-scan) over 30 epochs. |
| Checkpoint behavior | The [checkpoint tests](praos.md#rejection-and-fork-tests) cover stale keys, rollback and stopping at the last authenticated distribution. |
| Private relay and fork recovery | The [combined run](combined.md#what-happened) checked relay catch-up and separate 51- and 59-block rollbacks. |
| Full ledger, epochs 640–669 | [Full validation](replay-evidence.md) passed on 638,103 blocks from the converted checkpoint. All 60 maps matched independent credential sums. The separate release study requires native preparation from genesis. |
| Sustained multi-node load and faults | Open. The [full-size private pair](sustained.md#full-size-producer-and-relay) matched 4,105 signed blocks, 56,560 transfers and 21,253 script spends across 13 epochs. A [longer restart exercise](snapshot-pressure.md#signed-restart-under-continuing-demand) matched 8,201 signed blocks, 101,369 transfers and 32,925 script spends across 11 epochs. Under [concentrated demand](burst.md#signed-full-size-trials), the same build stopped at both invalid blocks’ parents and recovered from a separate 77-block rollback. Independent-host deployments and representative production traffic remain outstanding. |
| Performance | Open. Require strict one-sided 95% upper bounds on the median paired increase over upstream for each workload and hardware class. Limits are 1% added sync time, 2% added peak RSS and 1 ms each for forging and validation p99. One [calibration](node-clocks.md#clock-sensitivity) exceeded the latency thresholds on diagnostic binaries and the producer memory threshold on original binaries. No v2 production pair has been accepted here. See the [preregistration and statistical method](statistics.md). |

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

### A wrong root can pass every issuer check

The negative control in [the reconstruction](../readiness/v2_history.py) applies replacements as early as initial registrations. That changes one VRF hash in each of four distributions. The affected pools produced zero blocks during those four disputed epochs. Even the deliberately wrong tables reproduce **all 638,103 issuer pairs**. Comparing only issuers would miss the error. The complete roots expose it.

| Disputed current epoch | Pool prefix | Independent snapshot comparison |
| ---: | --- | --- |
| 647 | `b5dccc08f211` | Current in 647 |
| 650 | `0ac4b2cb44ac` | Forecast in 649 |
| 656 | `a50d1fd3cda9` | None available |
| 669 | `30b950b3afb5` | Current in 669 and forecast in 668 |

See the four `earlyReplacement` entries in the [distribution records](../results/qualification/distributions.json). Including the preceding forecasts would make 169,886 block positions in eight epochs depend on the disputed roots. This is a sensitivity count. The [full validation run](replay-evidence.md) matched the original reconstruction on all four disputed roots. Include a non-producing pool that rotates its VRF key in the CIP interoperability vectors. Require complete map comparisons even on epochs with no block from the changed pool. Preserve the existing digest and 34-byte extension.

## Native election comparison

[These fixtures](../results/qualification/historical-pd.cbor.gz) preserve the original `nesPd` bytes from eleven hashed Conway states and 31 original blocks. The [expected digest pairs](../results/qualification/native-history.json) cover the last block of epoch 639 and the first block of each epoch 640–669. They include 423 transaction IDs. Each sampled first block must point to the independently recorded tip of the previous epoch. The blocks are separated by gaps.

The [driver](../readiness/native_history.py) prepares 32 distributions with 90,680 entries including repeated pools. Eleven raw maps contain 31,120 entries. Each of the nine overlapping maps from epochs 647–649 and 664–669 must equal the reconstruction pool by pool. The two remaining raw maps anchor epochs 639 and 670. For the other 21 epochs, encode the verified weights and registration hashes in the ledger's historical three-field individual stake format. The two Python algorithms agreed on all expected combined digests under the private network magic 20261228.

The [candidate diagnostic](../devnet/lifecycle/Main.hs) decodes blocks and pool maps using the pinned Haskell packages. It injects the active distribution and the next distribution into the fields read by the unmodified commitment function. For each body, compare cold computation, promotion from the previous pair and freshly primed state. Repeat with four early key changes and require exactly eight different digests. A separate run substitutes the premature epoch 656 map while retaining the correct claim. The diagnostic must first fail on the epoch 655 forecast. The production mainnet activation predicate must stay disabled.

The [independent proof comparison](../readiness/native_proofs.py) verifies both roles at every one of the 31 sample digests. The two Python builders produced byte-identical proofs for 175,672 pool openings and all 423 transaction paths. Both verifiers rejected the same 1,229,704 pool cases and 2,115 transaction cases. Each mutation counts once across both verifiers. These counts include repeated pools and overlapping maps. The [per-epoch records](../results/qualification/native-proofs.json) pin the input digest, both roots, the transaction root, a SHA-256 transcript of pool IDs and openings in role and pool order, and the case counts. The Haskell comparison tests the combined digest. Proof generation and rejection here are Python checks.

The first command checks the Python fixtures offline. The second re-extracts the exact inputs from 11 snapshot prefixes and 31 hash-pinned immutable archives with curl and Python. Allow several gigabytes of transfer. The third uses the v2 lifecycle binary and the Conway configuration of the private fork trial. The [fork driver](../readiness/election_fork.py) also invokes this comparison before removing the trial directory.

```sh
python3 readiness/native_history.py
python3 readiness/native_history.py --fetch
python3 readiness/native_history.py --candidate "$BUILD/check-lifecycle" "$FORK/config.json"
python3 readiness/native_proofs.py
```

The [pinned node job at 602bf5a](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53137458500/job/164547449891) passed the comparison for both sets of 31 inputs, including the required failure at the epoch 655 forecast. The job also ran the [fork and restart trial](#competing-forecasts). It rolled back 59 blocks after a common prefix ending at slot 65, adopted the 703-block branch and replayed 352 immutable blocks through the first boundary. The [job notice](../results/qualification/native-trial.json) records branch summaries. That run predates the executable and plan links in the paired study audit.

The synthetic state isolates commitment computation. It bypasses the ledger rules that generate the tables. No signer authenticated the injected state. The [native full replay](#full-validation-replay) remains required to test ledger derivation and the actual transitions.

## Historical transaction and commitment scan

Across epochs 640–669, both Python trie builders agreed on all 638,103 transaction roots. Both verifiers accepted all 5,570,192 transaction proofs and rejected a one-bit change to each claimed transaction ID. There were 85,980 empty blocks. Each verifier checked the same paths against synthetic v2 digests. The negative cases count claims, with each claim tested in both implementations. Proofs use original transaction body bytes including transactions marked script-invalid. No transaction ID comes from re-encoding a decoded body.

| Payload | Observations | Minimum | Median | p99 | Maximum | Total bytes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Original signed header | 638,103 | 857 | 859 | 863 | 865 | 548,415,181 |
| Transaction proof | 5,570,192 | 71 | 621 | 1,564 | 1,564 | 3,947,760,564 |

The proof includes the 32-byte election digest and the raw CBOR nodes along one path. It excludes the header, transaction ID, index, framing and transport. The total assumes one independent request for every transaction without sharing nodes. Percentiles use nearest rank over the entire population. The scan round-tripped every original signed header exactly and inserted the computed digest before measuring the extra bytes. **Every header grew by 34 bytes.** The historical signatures do not cover these hypothetical bytes.

The [block scanner](../readiness/v2_blocks.py) reads 640 immutable archives in 32 groups. The first 40 chunks supply two preparation epochs for registration changes. Each group is pinned by the SHA-256 of the concatenated binary SHA-256 file digests in chunk order. The last 600 chunk hashes come from [the mainnet manifest](../readiness/inputs.sha256). The first two group hashes are retained with the registration records. The archive service transports test bytes only. No aggregator signature or certificate is an input.

Checks include index offsets and CRCs, header hashes, four-part body digests, linked block numbers and hashes, and epoch tips. For each target epoch, the ordered SHA-256 over issuer pairs matches the independently scanned header index. The registration stream matches all 472 recorded events across 32 epochs. The v1 SHA-256 over slot and combined root matches the archived Haskell run in every target epoch. This checks transaction extraction against older evidence. The two v2 combiners use the reconstructed current and forecast inputs described above. Both depend on the same block extraction and stored weight archive.

[Per-epoch results](../results/qualification/blocks.json) retain the hash of each ordered stream of raw v2 roots and the hash of the ordered big-endian slot, epoch and transaction count records. The [native replay checker](../readiness/v2_replay.py) now compares both transcripts and both election roots for every epoch, including the gaps between independently archived snapshots. A disagreement requires investigation of both the fixture and the native run. Agreement on these synthetic digests cannot establish script validity, ledger state correctness, chain selection or settlement.

### Reproduction

With the repository requirements installed, the first command checks the archived records offline. The second fetches and verifies the original archives. For repeated runs use `--downloads "$CACHE"` in place of `--fetch` to keep the archives. Allow several gigabytes of transfer. The third command performs a fresh measured scan on Linux and checks its deterministic results against every archived epoch. It requires a new output path.

```sh
python3 readiness/v2_receipts.py
python3 readiness/v2_receipts.py --fetch --jobs 12
python3 readiness/v2_profile.py /tmp/v2-profile.json --jobs 12
```

### Measurement conditions

The first completed pass took 1,194.71 seconds with 12 worker processes on a shared Xeon E5-2673 v4 host. This wall clock includes downloads, decompression, both positive and negative proof checks and reporting. We discarded a launch after identifying nondeterministic certificate ordering in CBOR sets, then a partial run when the provider truncated output lines at 500 characters. The completed export used shorter segments. Both completed runs required at most one registration per transaction and checked the registration transcript. The offline archive check reads retained summaries. Only a fresh scan reruns every proof.

A second 12-worker pass on a Ryzen 9 3900X took 479.01 seconds and reproduced the SHA-256 of all 32 epoch records, including both preparation epochs. The two runs used Python 3.12.16, cbor2 5.6.5 and zstandard 0.25.0. The [measured pass](../results/qualification/profile.json) started the largest epoch first. The [measurement script](../readiness/v2_profile.py) clocks each successful Python proof verification with `perf_counter_ns`. The measurement excludes constructing the proof, preparing verifier arguments and checking the altered claim. It includes the verifier's own decoding. The reference accepts hexadecimal fields and the second verifier uses bytes. The different hosts, schedules and instrumentation preclude a throughput comparison.

| Verifier | Successful checks | Mean per check | Range of epoch medians | Range of epoch p99s |
| --- | ---: | ---: | ---: | ---: |
| Reference | 5,570,192 | 30.65 µs | 23.16–43.00 µs | 36.54–52.45 µs |
| Independent | 5,570,192 | 51.59 µs | 41.45–69.62 µs | 65.94–85.11 µs |

Epoch 660 accounted for 1,780,896 transactions and the largest worker high-water mark of 331,920 KiB (324.14 MiB). Linux `ru_maxrss` includes archive processing, Python and retained samples in that worker. It can include earlier tasks in the same process. It cannot measure aggregate peak memory or incremental node RSS. The mean divides total positive verification nanoseconds by the total check count. The p99 range reports separate epoch order statistics. These timings have no paired upstream control or confidence bound and cannot qualify full-node performance.

The dedicated VM attempt ended before transferring mainnet data because its assigned SSH endpoint refused connections. Both successful scans ran as disposable container jobs. Neither passed through the dedicated Linux qualification runner.

## Canonical commitment field

The [CIP](https://github.com/jtranq/CIPs/blob/c94cc2cb3f04ece726448f1cd6c7baefdd6e8dcc/CIP-consensus-commitments/README.md#header-and-validation) requires exactly `58 20` followed by the 32 digest bytes. The [earlier implementation](https://github.com/jtranq/cardano-consensus-commitments/blob/d7713750b9477cffa86cafc23a6e719c806db446/upstream/ledger.patch#L764-L768) read that field with the general hash decoder. At the pinned revision the [hash instance](https://github.com/IntersectMBO/cardano-ledger/blob/526942ec923cff341ade0560740e5f2834e582ee/libs/cardano-ledger-binary/src/Cardano/Ledger/Binary/Decoding/DecCBOR.hs#L555-L561) delegates to packed bytes, and the [ByteString instance](https://github.com/IntersectMBO/cardano-ledger/blob/526942ec923cff341ade0560740e5f2834e582ee/libs/cardano-ledger-binary/src/Cardano/Ledger/Binary/Decoding/DecCBOR.hs#L416-L418) calls [decodeBytes](https://github.com/IntersectMBO/cardano-ledger/blob/526942ec923cff341ade0560740e5f2834e582ee/libs/cardano-ledger-binary/src/Cardano/Ledger/Binary/Decoding/Decoder.hs#L356-L363). At decoder version 12 that path allows indefinite strings. Digest width alone cannot enforce the CIP encoding.

The [change and executable properties](../devnet/v2/ledger.patch) use `decodeBytesCanonical` followed by the existing typed hash width check for the eleventh field alone. The first ten fields keep the era's decoder. The encoder, KES message, hash domain and activation rule are unchanged. The property tests ordinary hash decoding as a control, accepts legacy and extended producer output, checks the exact 34-byte increase and rejects indefinite, longer length prefixes and wrong digest widths at decoder versions 10 and 12. Reproduce with `bash devnet/build.sh "$BUILD" v2 --negative`. No CIP format change is needed.

A successful build writes `honest.inputs` and, when requested, `v2-analyser.inputs` before restoring source files. Keep both alongside the executables and plans. The [replay checker](../readiness/v2_replay.py) verifies the receipts against the actual binaries and plans, the commitment module above and the compiled Praos source file with SHA-256 `4131957b2b84a669abecb1fdd56250b53cae422851726d82b25844359e6d27a4`. The private suite and paired audit also check the relevant receipts. These records detect accidental mixing. An independent rebuild still needs a trusted source and toolchain.

The [first canonical codec run](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53218516162/job/164803410285) passed the native encoding properties and both upstream patch checks. It stopped before the private suite because the initial receipt checker required the unmodified commitment module in the diagnostic analyser. Applying the [observer patch](../readiness/v2-replay.patch) to the exported tree reproduced the mismatch. The analyser module has SHA-256 `e6cfca861f76a5c8c8a8f982458e5a06a0187a4fa09beb25137c7d20dfcae878`. The corrected check requires that hash only for the analyser and the original hash only for the node. The regression test applies the real observer patch and rejects either substitution. No node code changed in this correction.

## Adversarial encoding

The [comparison script](../scripts/check_independent.py) also gives each of 14 malformed transaction paths its own correctly rehashed anchor. This prevents a root mismatch from hiding a parser error. Both verifiers reject nonminimal and indefinite CBOR, surplus bytes, bad widths and nibbles, unary or malformed branches, empty extensions and extensions leading to leaves or other extensions. Positive syntax controls cover all unsigned CBOR width changes through the maximum 64-bit index. These are isolated path tests, with no claim that a block contains that many transactions.

Run `python3 scripts/check_independent.py` to check eight valid and 18 invalid synthetic pool openings too. These use both roles with opaque sibling hashes, including a zero total, 63 consecutive unpaired carries, the final in-range index and a 64-sibling path of 2,073 bytes. The tests can represent the maximum unsigned count without allocating a full map. They reject empty maps with a purported member, out-of-range indices, excessive stake, inconsistent totals, wrong epochs, unknown roles, a zero denominator, padded carries and a surplus byte. Both verifiers check these cases against digests built for the proposed paths. This tests membership syntax. It cannot prove the existence of the other leaves. The low-level reference builder now rejects Boolean and floating-point roles just like the independent builder. The top-level builder already checked the type.

## Rejection on reapplication

The CIP requires the same commitment check when reapplying a block. The pinned [Shelley ledger implementation](https://github.com/jtranq/ouroboros-consensus/blob/0321b5ae88ea871e315998efb657fd3ceed42585/ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Ledger/Ledger.hs#L634-L726) compares expected and supplied roots after the body transition succeeds. The [reapply helper](https://github.com/jtranq/ouroboros-consensus/blob/0321b5ae88ea871e315998efb657fd3ceed42585/ouroboros-consensus/src/ouroboros-consensus/Ouroboros/Consensus/Ledger/Abstract.hs#L126-L172) skips ordinary ledger checks with `ValidateNone`. Its contract assumes the block already passed on the very same parent. The [hard-fork wrapper](https://github.com/jtranq/ouroboros-consensus/blob/0321b5ae88ea871e315998efb657fd3ceed42585/ouroboros-consensus/src/ouroboros-consensus/Ouroboros/Consensus/HardFork/Combinator/Ledger.hs#L269-L279) replaces every error on that path with the same wrong-era diagnostic.

The [lifecycle checker](../devnet/lifecycle/Main.hs) gains a `--reject` probe for the signed first block from each incompatible producer. The [private suite](#rechecking-a-private-suite) keeps the missing-field and false-forecast blocks with their original public genesis files. For each case the probe constructs the initial state, repeats from a disk round trip and requires these outcomes on each parent.

1. Full application and application with `ValidateNone` both return `InvalidCommitment` with exactly the freshly derived root and the observed field, including absence.
2. Forcing the public reapplication result stops with the pinned wrapper's specific invariant error. An arbitrary exception or a returned state fails the test.
3. The independent checker rejects the signed claim. The Python reference checks the probe's exact roots and the live validator's reason.

The second step deliberately violates a trusted-input precondition in an isolated test process. It does not model peer submission. Keep validation of untrusted blocks and replay of previously validated blocks distinct in the CIP. Require both paths to prevent a ledger update with a mismatched root. Retaining the original error in trusted replay diagnostics would help operators distinguish a bad commitment from an era mismatch. This requires no header change.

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

The [compiler log analysis](#compiler-warnings-and-era-scope) locates the same warnings in the later v2 run.

To compare the archived result with the original notice while GitHub retains it, run the following from the repository root with GitHub CLI and Python.

```sh
gh api repos/jtranq/cardano-consensus-commitments/check-runs/164235799314/annotations \
  --jq '.[] | select(.title == "V2 competing branches") | .message' \
  | python3 -c 'import json,sys
with open("results/qualification/private.json") as f:
    if json.load(f)["report"] != json.load(sys.stdin):
        raise SystemExit("different private trial")'
```

### Compiler warnings and era scope

The [full v2 build log](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53137458500/job/164547449891) identifies three warnings. The diagnostic patch introduced one unused import in `DBAnalyser/Block/Cardano.hs`. The current patch drops that import. The two incomplete matches are in `cardano-rpc-11.5.0.0`, built alongside `cardano-api-11.12.0.0`.

| Conversion in the pinned RPC package | Missing pattern | Later upstream handling |
| --- | --- | --- |
| [Simple script to UTxO RPC](https://github.com/IntersectMBO/cardano-api/blob/30e6ca3fb0a94d1f7308434d964a5a6fc1b85e41/cardano-rpc/src/Cardano/Rpc/Server/Internal/UtxoRpc/Type/Script.hs#L51) | `RequireGuard` | [Empty message](https://github.com/IntersectMBO/cardano-api/blob/7798830994c26c79ae5f983756afd8653e864f1d/cardano-rpc/src/Cardano/Rpc/Server/Internal/UtxoRpc/Type/Script.hs#L68) |
| [Witness index to purpose](https://github.com/IntersectMBO/cardano-api/blob/30e6ca3fb0a94d1f7308434d964a5a6fc1b85e41/cardano-rpc/src/Cardano/Rpc/Server/Internal/UtxoRpc/Type/TxEval.hs#L110) | `ScriptWitnessIndexGuarding` | [Guarding purpose with unspecified RPC encoding](https://github.com/IntersectMBO/cardano-api/blob/7798830994c26c79ae5f983756afd8653e864f1d/cardano-rpc/src/Cardano/Rpc/Server/Internal/UtxoRpc/Type/TxEval.hs#L117-L130) |

The later source is [11.6.0.1](https://github.com/IntersectMBO/cardano-haskell-packages/blob/12877c0bd5ef48a53bb28456f123707b8055a78a/_sources/cardano-rpc/11.6.0.1/meta.toml). The [node dependency range](https://github.com/IntersectMBO/cardano-node/blob/206291115de9cc2c6661827e60748468062f421b/cardano-node/cardano-node.cabal#L145) excludes it. The Conway commitment path does not call these RPC conversions. The era translation probes do not exercise them either. Guard semantics remain an [upstream RPC issue](https://github.com/IntersectMBO/cardano-api/issues/1263). Before qualifying a Dijkstra deployment, test the actual RPC conversion paths on a compatible upstream set and repeat qualification on that build. The findings give no reason to change the commitment encoding. The workflow also reported a Node.js runtime deprecation for its cache action.

While the logs are retained, inspect the matching warning lines with the GitHub CLI.

```sh
gh api repos/jtranq/cardano-consensus-commitments/actions/runs/53137458500/logs |
  python3 -c 'import io, sys, zipfile
logs = zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read()))
path, = [p for p in logs.namelist() if "/" not in p and "(v2)" in p]
lines = logs.read(path).decode().splitlines()
for i, line in enumerate(lines):
    if "warning: " in line and ".hs:" in line:
        print("\n".join(lines[i:i+5]))'
```

## Encoded header cost

The [wire measurements](../results/qualification/independent.json) re-encode all 21,444 epoch 640 headers byte for byte, then append a fixed-size placeholder digest to each original header body. Original lengths range from 857 to 865 bytes. Every extended encoding adds 34 bytes. Over the epoch that adds 729,096 bytes to 18,429,135 bytes of raw headers, or 3.96%. The signatures on the original headers would not authenticate the altered bytes.

Across the 638,103 blocks in the [historical window](../results/readiness/0-on.csv), the measured increase is 21,695,502 bytes, or 0.385% of 5,637,384,934 original block bytes. Network protocols can transfer headers more than once. The byte count excludes framing, retransmissions, forks, index growth and proof requests. It cannot establish the 1% synchronization limit.

## Era boundaries

The [lifecycle checker](../devnet/lifecycle/Main.hs) uses hard-fork test configurations to exercise Babbage to Conway and Conway to Dijkstra at slot 2400. Check an absent Babbage cache, a primed translation, fresh versus cached digests on the boundary, the disabled legacy and mainnet domains and a rebuilt Dijkstra cache. The separate [live rehearsal](activation.md) follows a Babbage snapshot, the activation edge, two linked transactions across eras and the Dijkstra successor on an accelerated private network. Activation still needs an agreed public era, codec and upgrade rehearsal.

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

## Three-node script and relay trial

The [v2 workload](../readiness/v2_network.py) assigns the 2,875 archived epoch 640 weights to private pool IDs. One pool signs. The producer sends blocks to two validating relays over separate loopback TCP proxies targeting 90.84 and 209.39 ms round-trip delay. The driver submits dependent payments and Plutus V2 spends following the pinned [traffic sample](../results/readiness/traffic.csv). It submits a wrong script answer before the first correct script spend, stops the distant relay after one eighth of the schedule and restarts it once the producer reaches epoch one. The recorded heights after shutdown and before restart must straddle the first boundary. At least one script spend must be included in each of epochs zero, one and two. The earlier 96-row trials below used a quarter-schedule stop and halfway restart and did not enforce these coverage checks.

The checker requires identical block bytes through a common endpoint on all three nodes, the scheduled transaction IDs in order, no script-invalid indices, a specific phase-two rejection and a relay that fell behind and caught up. Both Python commitment implementations check every signed field against the observed epoch snapshots. The implementations compare every pool opening at each epoch's first block and every transaction path at its containing block. Each proof is bound to that block's signed field. They must agree on seven invalid cases per pool opening and five per transaction path. Every forecast must become the next active root. The first active stake change must match the deposits actually included in epoch zero. Final snapshots must match at both relays. These checks assume static pool registrations and use the ledger views from the live trial.

| Configuration | Genesis outputs | Demand rows | Slot length | Epoch length |
| --- | ---: | ---: | ---: | ---: |
| CI | 50,000 | 224 | 10 ms | 3,200 slots |
| Larger exercise | 10,734,520 | 1,024 | 100 ms | 14,000 slots |

The 224 demand rows specify 2,317 transactions including 579 Plutus V2 spends. The larger schedule specifies 8,919 transactions including 2,230 script spends. Use a new output directory for each trial. The second command checks the compressed archive offline. The larger configuration streams dormant initial funds, gives the nodes 1,200 seconds of lead time and sets a 16 GiB heap ceiling per process. Plan disk space for all three local databases and memory for all processes and their non-heap allocations. Keep the larger exercise separate from CI.

```sh
python3 readiness/v2_network.py "$SMALL" --run "$BUILD" "$CLI"
python3 readiness/v2_network.py "$SMALL"
python3 readiness/v2_network.py "$LARGE" --run "$BUILD" "$CLI" --scale
```

The [paired study audit](statistics.md) can recheck both private trials and compare their binary and Cabal plan digests with the performance candidate. Keep the full build directory, fork and relay output directories together. For the fork the offline checker reconstructs both histories, the common prefix and rollback depth, the winning branch's immutable transcript and the exact resumed boundary. Actual adoption and restart are live observations.

The live run retains public registration data, block bytes, transaction order, snapshots, output probes and link counters in `network.cbor.gz` plus a digest in `summary.json`. Ephemeral signing keys stay in the temporary node directories. The offline check cannot independently observe the live processes, network delay, actual outage or rejected submission. The [suite archive](#rechecking-a-private-suite) supports offline reproduction. A dormant output count and a single script shape cannot establish sustained production load. The [competing fork trial](#competing-forecasts) still runs separately. Do not combine those runs into a production-scale pass.

### Observed private result

The [v2 job at 13e38b4](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53139340979/job/164553294973) passed on the same commit as [Python review](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53139340920) and [Haskell conformance](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53139340919). The [retained notices](../results/qualification/relay-trial.json) identify the same node executable, Cabal plan and CLI in the relay and fork trials. The node SHA-256 begins `4c57ca914be66565` and the plan SHA-256 begins `d87038913c0d313a`. These are identities for this build only.

| Observation | Measured result |
| --- | ---: |
| Blocks in epochs 0, 1 and 2 | 69, 62 and 1 |
| Initial UTxOs and pool registrations | 50,000 and 2,875 |
| Transactions and Plutus V2 spends | 1,377 and 344 |
| Valid pool openings and rejected mutations | 17,250 and 120,750 |
| Valid transaction paths and rejected mutations | 1,377 and 6,885 |
| Distant relay height before stop and after catch-up | 23 and 131 |
| Producer height at restart request | 48 |
| Near and distant proxy bytes, both directions | 1,324,911 and 1,321,984 |

All three nodes agreed through block 131. The trial observed one epoch-two block, enough to check promotion but insufficient to measure sustained performance after promotion. Link counters include protocol traffic and catch-up. They do not isolate incremental bandwidth. The separate fork trial at 1,000 outputs switched from a 62-block branch to a 623-block branch. After 60 blocks of rollback the node matched the winning view on restart. Fresh replay checked the first 316 blocks through the epoch-one boundary. The checks on both frozen branches and the resumed digest passed. This run retained notices only. Repeat runs generate new signing keys and distinct histories.

### Four epochs with a relay outage

The [v2 job at bf10710](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53153653413/job/164598289613) passed on the same producer binary and Cabal plan as the [previous private replay](#private-credential-replay). See the [observations and manifest](../results/qualification/private-promotion.json). One producer and two validating relays agreed on 233 blocks with 50,000 initial outputs and 2,875 registered pools. The distant relay reported height 27 before shutdown. The producer was at height 28 after shutdown, passed the first epoch-one block at height 64 and reached height 65 before the relay was restarted. The relay caught up to height 232. This preserved script traffic through both sides of each of three boundaries.

| Epoch | Blocks | Transactions | Plutus V2 spends |
| --- | ---: | ---: | ---: |
| 0 | 64 | 781 | 195 |
| 1 | 65 | 798 | 200 |
| 2 | 84 | 644 | 161 |
| 3, partial | 20 | 94 | 23 |
| Total | 233 | 2,317 | 579 |

Both Python implementations agreed on 23,000 pool proofs, 2,317 transaction proofs and rejection of 161,000 pool mutations and 11,585 transaction mutations. The separate fork run rolled back 84 blocks of an 86-block chain, recovered a 647-block chain and fully replayed 314 immutable blocks through the first boundary.

The payment test covered 129 signed blocks. From the relay's immutable database, the analyser fully validated 65 epoch-zero blocks and the first epoch-one block. The current stake at that boundary was 720,000,000,000,000 lovelace and the forecast was 720,000,100,000,000. The 100 ADA difference matched the one payment. Both maps included three pools and two had produced no blocks in the observed portion of each epoch. The resumed record reproduced the changed credential maps and the next signed boundary promoted the forecast. In both signed negative controls the [typed rejection and reapplication tests](#rejection-on-reapplication) passed on the initial and restored states. CI repeated them on the downloaded archive and detected all six altered copies. To recheck the retained archive use `RUN=53153653413` and `JOB=164598289613` at `bf10710` with the [suite instructions](#rechecking-a-private-suite).

The faults were exercised in separate trials on a single build. Neither the 50,000-output relay workload nor the 1,000-output fork reaches mainnet scale. Sustained faults and competing chains at production load remain open.

## Full-size upstream fixture

One unmodified 11.2.4 Linux producer loaded the large genesis, processed the entire demand file and rejected the deliberately incorrect Plutus redeemer. The [archived observations](../results/qualification/upstream-capacity/summary.json) cover three epoch transitions. Each script spend uses the same Plutus V2 program. The workload has 10,734,520 initial outputs and 2,875 private registrations with the historical weights. Most outputs are dormant enterprise addresses. The test uses private magic 20261228, 10 ms slots, 14,000 slots per epoch, two GHC capabilities and an 11 GiB heap limit. Demand is paced by block adoption. This is a capacity check for one stock node on a 16 GiB Linux workspace.

| Private epoch | Blocks | Transactions | Plutus V2 spends | Deposits |
| --- | ---: | ---: | ---: | ---: |
| 0 | 299 | 2,973 | 743 | 266 |
| 1 | 351 | 2,907 | 727 | 298 |
| 2 | 239 | 2,092 | 523 | 207 |
| 3, partial | 144 | 947 | 237 | 115 |
| Total | 1,033 | 8,919 | 2,230 | 886 |

The endpoint was slot 48,145. At the first boundary 2,987 transactions had been submitted and 2,973 had reached the chain. Counting submissions instead of inclusions would therefore use the wrong transaction cutoff. The 266 included deposits moved 26,600 ADA into delegated stake. Using the actual recipient credentials reproduced every epoch-two pool balance. The node's Linux `wait4` high-water mark was 8,076,912 KiB (7.70 GiB) including startup. The 226.67 s from launching the process to checking the three sampled dormant outputs includes waiting for the chosen genesis time. Neither measure estimates incremental overhead.

The [capacity checker](../readiness/v2_capacity.py) reconstructs the full 740,845,964-byte initial funds file and the final Shelley genesis in temporary storage. It compares their digests, counts entries, checks genesis delegations, issued header keys, block linkage and body hashes, verifies the submitted transaction order against inclusion, and checks script witnesses and the ledger's invalid-index list. It reconstructs both election roots per epoch with the two Python implementations and rechecks all 8,919 transaction paths and 44,595 negative cases against hypothetical v2 digests. The stock headers have ten fields and do not sign those digests. The compact archive contains public genesis data, snapshots, demand IDs, block bytes and run observations. It cannot authenticate the host, prove script execution offline or replay consensus and ledger validation by itself.

With the repository requirements installed, run the first command to recheck the retained inputs. The remaining commands start a new single-node trial on Linux. Set `WORK` to an empty work directory and `OUT` to a new path. New keys change the schedule, hashes and measurements.

```sh
python3 readiness/v2_capacity.py results/qualification/upstream-capacity
gh release download 11.2.4 --repo IntersectMBO/cardano-node \
  --pattern cardano-node-11.2.4-linux-amd64.tar.gz -O "$WORK/tools.tgz"
echo "fb69ec27ecf7ccaa9b44cdc0d4b3cc1e1a97898947b649a451faa9cd48ed5540  $WORK/tools.tgz" | sha256sum -c -
tar -xzf "$WORK/tools.tgz" -C "$WORK"
python3 readiness/v2_capacity.py "$OUT" --run "$WORK/bin/cardano-node" "$WORK/bin/cardano-cli"
```

The release producer and CLI report node revision `206291115de9cc2c6661827e60748468062f421b`. No v2 node, validating peer, competing fork or paired performance comparison participated in this run. A production exercise still needs the full candidate network under sustained load and faults. Do not combine this upstream result with a small v2 run to claim that criterion.

## Full-size trials on one build

The private runs below predate the canonical field change and used the same earlier executable, SHA-256 `4c57ca914be6656593ba927ccfa0347b478a7d6c37f534cc17f789befd3f76ad`, and Cabal plan, SHA-256 `d87038913c0d313a54ca6a9024e034da1fa2794f76d156e92c254acb22390d8c`. The [qualification tests](../readiness/test_qualification.py) compare their manifests, CLI, source, binary and plan identities. The two faulty producers are separate fixtures. Each trial uses fresh keys and a new private genesis with 10,734,520 outputs and the same pool weight multiset.

| Exercise | Observation | Evidence |
| --- | --- | --- |
| [Relay restart](#two-nodes-at-full-utxo-count) | Recovered the full 1,033-block prefix after missing a boundary | [Record](../results/qualification/full-size-pair.json) |
| [Missing commitment](#signed-rejection-during-script-traffic) | Rejected height 701 and stayed at 700 | [Record](../results/qualification/delayed-controls.json) |
| [Signed false forecast](#signed-rejection-during-script-traffic) | Rejected height 617 and stayed at 616 | [Record](../results/qualification/delayed-controls.json) |
| [Competing branches](#partition-under-script-traffic) | Discarded 63 blocks and recovered both winning distributions | [Record](../results/qualification/full-size-fork.json) |

These are short, separate two-process exercises on loopback. The 1,024 demand rows control transaction counts and target sizes. They do not reproduce production timing, churn through the full UTxO set or exercise a representative range of Plutus programs. The next qualification run should measure sustained throughput, workload diversity, stalls, rejected submissions and recovery while faults recur on separate machines. Preserve the same candidate identity across replay, load and performance studies. The results so far support retaining the 34-byte extension.

## Two nodes at full UTxO count

The [v2 run at bf592a5](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53158967925/job/164614955374) matched all 1,033 blocks through slot 54,291 in both databases. The relay reported height 95 before stopping. It missed the first boundary at height 342. Its socket reopened at producer height 662 and it reached height 1,034. The audit stops at height 1,032, the last scheduled observation. The [job record](../results/qualification/full-size-pair.json) binds the validator to the same executable, build plan and CLI as the three-node trial and the separate 62-block rollback in this job.

| Private epoch | Blocks | Transactions | Plutus V2 spends | Delegated deposits |
| --- | ---: | ---: | ---: | ---: |
| 0 | 342 | 3,477 | 869 | 305 |
| 1 | 325 | 2,529 | 633 | 274 |
| 2 | 168 | 1,379 | 344 | 144 |
| 3, partial | 198 | 1,534 | 384 | 163 |
| Total | 1,033 | 8,919 | 2,230 | 886 |

The 305 epoch-zero deposits added 30,500 ADA to the active stake in epoch two. Reconstructing the deposits by delegation matched every promoted pool weight. Two implementations agreed on 23,000 pool openings and rejected 161,000 mutations across the four first blocks. They checked all 8,919 transaction paths and rejected five mutations per path. The producer rejected the incorrect Plutus redeemer. This test did not send it a signed false forecast.

The [upstream run](../results/qualification/stock-pair/summary.json) independently matched 1,033 ten-field blocks through slot 54,199. Its relay stopped after reporting height 94 and reached 1,034 after restart. The two runs used different machines, keys, slot assignments and inclusion schedules. Process peaks in KiB were 6,166,688 for the v2 producer and 5,092,032 then 6,097,440 for its relay. Upstream recorded 6,049,996 and 5,212,588 then 6,001,552 respectively. Both trials ran on loopback, used accelerated epochs and repeatedly evaluated one script. Most outputs stayed dormant. These observations cannot estimate paired overhead or establish sustained production capacity. They provide no reason to change the 34-byte encoding.

The [two-process trial](../readiness/v2_pair.py) runs a producer and a validating relay with separate databases. Each receives the same 10,734,520 initial outputs, 2,875 private registrations, two runtime capabilities and a 6,000 MiB heap limit. The producer submits the same 1,024 demand rows as the [single-node preflight](#full-size-upstream-fixture) and checks rejection of the incorrect redeemer. A TCP proxy targets 90.84 ms round-trip latency. The driver stops the relay at producer height 96. The producer keeps accepting payments and Plutus spends. Once epoch one starts, the driver launches the relay in a separate thread so that rebuilding its ledger does not suspend transaction submission.

Check the producer heights just after shutdown and just before restart against the first block of epoch one. Require identical block bytes in both databases over the observed prefix. Reconstruct both genesis files and all initial delegated balances, check every transaction ID and script position and reconstruct the promoted balances from the actual deposits. On v2, also verify the signed field at every block and compare every pool opening and seven mutations at the first observed block of each epoch. The checker reads both public chains from the compressed archive. A stock run requires the pinned ten-field release. It contributes no signed v2 evidence.

The smaller heap comes from a local capacity experiment. A test of the pinned node's V2LSM backend with 50,000 outputs stopped at ledger initialization when Linux refused `setupURing` with `Operation not permitted`. Using the ordinary V2InMemory backend, the stock node at the lower heap limit loaded all 10,734,520 outputs, answered three dormant-output queries and forged a block. Its peak through shutdown was 5,186,048 KiB. This startup measurement motivated the concurrent test. It supplies no performance bound.

Use the pinned CLI from the capacity check, a fresh output directory per run and the same build and suite manifest as the private tests.

```sh
python3 readiness/v2_pair.py "$PAIR" --suite "$EVIDENCE/suite.json" --run "$BUILD/honest" "$CLI"
python3 readiness/v2_pair.py "$PAIR" --suite "$EVIDENCE/suite.json"
python3 readiness/v2_pair.py "$CONTROL" --stock --run "$STOCK" "$CLI"
python3 readiness/v2_pair.py "$CONTROL" --stock
python3 readiness/v2_pair.py results/qualification/stock-pair --stock
```

The job downloaded both artifacts into fresh directories and reproduced both reports. The workspace could download the job log via GitHub CLI but received HTTP 403 on the artifact download. The [record](../results/qualification/full-size-pair.json) retains both artifact digests, the suite manifest and the complete pair summary. The GitHub artifacts expire on 15 January 2027. While retained, the following commands recheck the v2 result. The upstream archive is included in this repository.

```sh
gh run download 53158967925 -n v2-public-evidence -D "$EVIDENCE"
gh run download 53158967925 -n v2-full-size-pair -D "$PAIR"
echo "b4a81662366a0a5d122a01363f2ce770df89fd6537df3ef1d44323922f3e6d10  $EVIDENCE/suite.json" | sha256sum -c -
echo "7eac439d167563042afbe2531cf873894e4681b0c722c3e8d110dee06523f254  $PAIR/network.cbor.gz" | sha256sum -c -
python3 readiness/v2_pair.py "$PAIR" --suite "$EVIDENCE/suite.json"
```

The [candidate workflow](../.github/workflows/candidate.yml) enables this trial with the `full_size` dispatch input or a `[full-size]` push on main. The v2 job reuses the just-tested executable and requires the same node, Cabal plan and CLI hashes. It downloads and rechecks `v2-full-size-pair` after upload. Keep its summary and digest outside the temporary artifact store. The trial covers a relay outage and rejoin. It still needs competing branches, signed negative controls, a broader script and UTxO mix and longer runs under production conditions. A process peak or a sum of peaks cannot serve as an upstream comparison.

## Signed rejection during script traffic

Both [signed controls at 7bd7391](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53176186245/job/164669229330) passed with 10,734,520 outputs. The job subsequently failed in a separate partition trial. CI uploaded both rejection records, downloaded them afresh, checked the artifact digest and reproduced both reports before starting the partition. The [retained summary](../results/qualification/delayed-controls.json) has the executable and plan hashes, complete reports, typed retry observations, archive digests and later failure. Both reports identify the same validator as the earlier full-size relay exercise.

| Signed input | First invalid height | Slot | Transactions in that block | Accepted transactions | Accepted script spends | Final validator height |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Missing field | 701 | 28,007 | 5 | 6,443 | 1,611 | 700 |
| False forecast | 617 | 28,086 | 1 | 5,712 | 1,428 | 616 |

The validator reported `InvalidCommitment` for the exact header in each case. Its tip matched the valid parent byte for byte. The producer continued, completing all 8,919 transactions in each run. Each needed one retry after a `MempoolTxTooSlow` rejection, at 5.290969342 and 5.292708913 seconds respectively. These stalls require investigation before any latency claim. The tests establish functional rejection on a loaded node. They give no upper bound on performance overhead.

The workspace received HTTP 403 downloading the artifact. Some Actions notices were truncated at 4 KiB. Both complete JSON reports appeared twice in the job log, once before upload and once on recheck. The archived summaries use those matching copies. To check the original inputs while retained, use a fresh directory for each download. The control artifact expires on 15 January 2027.

```sh
gh run download 53176186245 -n v2-public-evidence -D "$EVIDENCE"
gh run download 53176186245 -n v2-delayed-controls -D "$CONTROLS"
echo "c7e26b328eb435691e0b71d2ce8fa2e86dd406ee1b78819d47b643ac3c493409  $EVIDENCE/suite.json" | sha256sum -c -
echo "e52781bfc19676647fb465a07e38685e956be6e399bd4553ba1ecf712f4a7d2f  $CONTROLS/missing/network.cbor.gz" | sha256sum -c -
echo "9c8685509db1cf7879576463d573f951401237fabcfedb01bbd4fd8b6461d60d  $CONTROLS/incorrect/network.cbor.gz" | sha256sum -c -
for fault in missing incorrect
do
  python3 readiness/v2_pair.py "$CONTROLS/$fault" --fault "$fault" --suite "$EVIDENCE/suite.json"
done
```

The [first full-size attempt at 180294f](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53169099383/job/164646973517) **failed** during the missing-field workload. After 7,807 submissions at the start of epoch three, a later submission received `MempoolTxTooSlow` with a duration of 5.193143701 seconds. The [job record](../results/qualification/delayed-timeout.json) preserves the transaction ID, exact reason, progress, tool hashes and smaller suite. The driver exited before collecting the validator's decision or starting the false-forecast workload. Neither case counts. The runtime also reported an 8.72 s maximum major GC pause on the producer. The data do not establish a causal link.

Subsequent functional trials allow one resubmission of identical bytes only after that explicit mempool rejection names the exact transaction ID. Every retry goes in the report. A second rejection, any other rejection or an ambiguous connection error stops the case. The checker still requires every scheduled transaction to appear exactly once in order. It checks any recorded retry against those IDs. A retry does not erase the original delay or qualify a performance observation. The workflow attempts both controls separately and still fails if either one fails.

The optional `late_controls` job input or a `[late-controls]` push on main selects two additional private producers. The build links the ordinary candidate first. Each test producer is built separately, with the same activation predicate as the candidate. They follow v2 until the first nonempty block of epoch two. On every nonempty block in that epoch, one omits the commitment and the other uses BLAKE2b-256 of the forecast root in place of the root. All other inputs to the digest stay unchanged. The producer can extend its own branch. The validator always runs the unmodified v2 executable identified by the private suite.

Use a fresh build and suite as described [below](#rechecking-a-private-suite), enabling the extra binaries when building. The two cases run sequentially. Each starts two fresh databases, uses the [same full-size genesis procedure and schedule](#two-nodes-at-full-utxo-count) and leaves the peer connected during both transitions. Each run checks the complete producer schedule separately from the shorter validated prefix.

```sh
V2_LATE_CONTROLS=true bash devnet/build.sh "$BUILD" v2 --negative
python3 readiness/election_trial.py "$EVIDENCE" --run "$BUILD" "$CLI" "$STOCK"
for fault in missing incorrect
do
  python3 readiness/v2_pair.py "$CONTROLS/$fault" --fault "$fault" --suite "$EVIDENCE/suite.json" --run "$BUILD/honest" "$CLI"
  python3 readiness/v2_pair.py "$CONTROLS/$fault" --fault "$fault" --suite "$EVIDENCE/suite.json"
done
```

The checker requires the exact first offending header hash, the independently expected commitment, the actual supplied value or its absence and an `InvalidCommitment` error. The validator's selected tip must equal the parent of that block, every retained prefix byte must match, and every observed valid candidate must belong to that prefix. The checker only accepts the specified departures from the encoding. Its expected roots after rejection refer to the producer's branch. The live node checks signatures and ledger validity. The offline reader checks the recorded data, including header width and body hashes. Synthetic tests with placeholder signatures only exercise that reader. A rejection on one branch alone cannot demonstrate recovery from a competing valid fork.

## Partition under script traffic

The [v2 run at 535dbb0](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53184705288/job/164696176497) passed the partition test. Both branches shared five blocks through slot 234. The smaller producer reached height 67 in epoch two, then restarted as a relay. It discarded 63 blocks containing 60 conflicting transactions with 15 script spends. The 305 delegated deposits on the winning branch in epoch zero increased the active stake in epoch two by 30,500 ADA. Substituting the winning distributions changed the computed commitment on every discarded block in epochs one and two.

The relay socket reopened at producer height 858. The first observed tip after the switch was height 148 at slot 6,324. The relay subsequently reproduced all 1,033 winning blocks through slot 42,546 and matched the final active and forecast distributions. The winning branch included 8,919 transactions with 2,230 script spends across four observed epochs. No submission needed a retry. Both implementations agreed on 23,000 pool openings at the first blocks of those epochs and rejected 161,000 mutations. This branch recovery is an observation of node chain selection. It establishes no settlement depth.

The [job record](../results/qualification/full-size-fork.json) includes both artifact digests, the pinned suite manifest, both branch summaries, process peaks and link byte counts. CI downloaded the partition archive and reproduced the full report in a fresh directory. The workspace received HTTP 403 downloading that archive. While the artifacts remain available through 15 January 2027, the following commands check the original records.

```sh
gh run download 53184705288 -n v2-public-evidence -D "$EVIDENCE"
gh run download 53184705288 -n v2-partition -D "$BRANCH"
echo "8ea69afc6194ac53268752b8f2b9e9c9766a2d1cc269219e3e1351f12aea7301  $EVIDENCE/suite.json" | sha256sum -c -
echo "c82a9228e5295b422b3a7f7d94efacea9f73ca737dc243077a32fd0882f52c3a  $BRANCH/network.cbor.gz" | sha256sum -c -
python3 readiness/v2_partition.py "$BRANCH" --suite "$EVIDENCE/suite.json"
```

The [partition trial](../readiness/v2_partition.py) starts two private producers on a loopback link with the full output count. After at least five shared blocks it closes the link. Both spend the same initial output. The primary submits 1,024 demand rows and sends payments to a delegated address. The second producer submits the first eight rows and returns payments to an enterprise address. Each branch exercises Plutus V2 and the incorrect redeemer. After observing an epoch-two block, the driver stops the smaller producer and restarts its database as a relay. It requires a new fork switch after restart, a shared prefix, competing descendants, rollback depth within the security parameter and identical winning blocks through the workload cutoff.

The audit follows parent hashes from each selected tip because a volatile database can still contain discarded blocks. It checks branch-specific stake and transaction roots, both recovered distributions, the conflicting spend and the losing branch's script positions. Substituting the winner's view into discarded blocks must change their calculated commitments in epochs one and two. The trial rejects a late socket reopening if no workload transactions remain. The selection event comes from the full node. Header validity alone cannot establish which fork to select or whether a block is settled.

Three upstream attempts at full UTxO count informed the design. The initial proxy waited for live connections during shutdown and timed out. The revised proxy closes both ends, with a regression test on a live socket. In the next attempt the split followed height 4 at slot 161. The primary submitted all 8,919 transactions, but the pool with the 701st largest weight did not reach a second boundary within 500 seconds. That run retained no competing tip trace.

The next attempt used the 601st largest weight. After a split at height 5, slot 132, the isolated node included all 60 conflicting transactions at slot 804. It forged 21 blocks through slot 10,795 and then stalled at height 26. The [filtered node trace](../results/qualification/forecast-stop.json.gz) records all 13,683 leadership checks observed in epoch zero. Of these, 12,587 reported that the pool was not the leader. All 1,075 checks after slot 12,917 reported `TraceNoLedgerView`. The distance from the last adopted block to the last slot in the calculated forecast window was `ceil(3 × 700 / 0.99) = 2,122`. A validator with no available ledger view cannot check the next leader. This failure occurred on upstream before any commitment comparison.

The [v2 attempt with the 601st weight](../results/qualification/delayed-controls.json) last observed the smaller producer at height 8 and slot 4,452. The primary reached epoch three. The driver timed out after 500 seconds without recording a second transition on the smaller branch. No rollback counts for that run. Only the upstream trace directly establishes the missing ledger view.

The revised partition fixture uses the 501st largest weight, preserving the full weight multiset. It raises the private security parameter to 1,350 and keeps 14,000 slots per epoch and an active slots coefficient of 0.99. The resulting forecast window spans 4,091 slots. The primary must still overtake the losing branch within the available forecast. The full-size partition uses 20 ms slots to allow a cold restart during the demand schedule. These are test parameters. They imply no change to Cardano's production settings or the CIP.

In a [reduced upstream pilot](../results/qualification/partition-pilot/summary.json) with 50,000 outputs, 5 ms slots and a 15-second startup allowance, the branches shared 43 blocks. The restarting node discarded 38 blocks, including 60 transactions and 15 script spends, and recovered the winning ledger. Its first observed winning tip was at height 90. The audit matched the first 1,033 blocks of the winning branch with 8,919 transactions and 2,230 scripts. The archive contains ten-field upstream headers only. Recheck the pilot or the earlier failed trace with the following commands.

```sh
python3 readiness/v2_partition.py results/qualification/partition-pilot --stock --pilot
python3 -m unittest discover -s readiness -p test_qualification.py -k disconnected
```

In the [full upstream run](../results/qualification/stock-partition/summary.json) the nodes shared five blocks through slot 463. The smaller producer reached height 59 at slot 29,711. It spent the same initial output on 60 transactions, including 15 Plutus V2 spends. The 272 delegated payments on the winning branch in epoch zero increased active stake in epoch two by 27,200 ADA. Both histories used the same 10,734,520 initial outputs and the same registrations.

The peer reopened at producer height 962. The next 70 observed winning blocks included 479 transactions. The peer discarded 55 blocks and first reported a winning tip at height 106, slot 5,625. After catching up it matched all 1,033 blocks through slot 43,367 and both final pool distributions. Recomputing the discarded branch's hypothetical commitments with the winning distributions changed every observed epoch-one and epoch-two digest. The upstream nodes did not sign those digests. Both peak RSS and observed link byte counts appear in the record. These measurements describe a functional trial on a shared host.

```sh
python3 readiness/v2_partition.py results/qualification/stock-partition --stock
```

Use workflow input `partition` or a `[full-fork]` push on main. The candidate job pins the same CLI, binary and plan used by the other private tests. For a local run use unused output directories.

```sh
python3 readiness/v2_partition.py "$BRANCH" --suite "$EVIDENCE/suite.json" --run "$BUILD/honest" "$CLI"
python3 readiness/v2_partition.py "$BRANCH" --suite "$EVIDENCE/suite.json"
python3 readiness/v2_partition.py "$UPSTREAM_BRANCH" --stock --run "$STOCK" "$CLI"
python3 readiness/v2_partition.py "$UPSTREAM_BRANCH" --stock
```

## Rechecking a private suite

On a successful v2 job from a push to main, the [workflow](../.github/workflows/candidate.yml) requests 14 days of retention for `v2-public-evidence`. The archive includes the original positive and negative blocks, initial public genesis data, both branches, replay rows, boundary traces and the relay workload. The workflow selects these files explicitly. The binary and plan hashes are measurements. The archive omits the executables, private keys and node databases.

The [corrected CSV trial at 08580b1](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53143347261/job/164565869170) checked the cold and resumed ledgers and generated the [first archived suite](../results/qualification/private-suite.json). All three nodes agreed on 151 blocks across epochs of 75, 75 and 1 observed blocks. They processed 1,377 transactions with 344 Plutus V2 spends. The distant relay stopped at height 19 and recovered to height 150. The separate fork discarded 75 blocks, recovered the 703-block branch and checked 350 immutable blocks. Both trials used the same binary and plan digests as the earlier 132-block trial. The archive was 1,658,418 bytes. The repository stores the notices, manifest digest and archive metadata. Direct download in the research workspace returned HTTP 403 at the storage redirect, so that run verifies the files before upload only.

For subsequent pushes, the workflow downloads the published artifact to a fresh directory, verifies its archive digest and uses the original manifest digest and original tools to check the downloaded copy. It then appends one byte in each of six disposable copies. The checker must identify the changed manifest, cold ledger CSV, resumed trace, both credential transcripts and relay report. The relay report mutation preserves its parsed JSON value. The manifest pins its exact bytes.

Use the checkout matching the job's commit and its pinned Python dependencies. Set `RUN` to the candidate lifecycle run ID and `JOB` to the v2 job ID. Keep the suite digest independently when saving a copy.

```sh
REPO=jtranq/cardano-consensus-commitments
PIN=$(gh api "repos/$REPO/check-runs/$JOB/annotations" \
  --jq '.[] | select(.title == "V2 private suite SHA-256") | .message')
gh run download "$RUN" --repo "$REPO" -n v2-public-evidence -D "$EVIDENCE"
python3 readiness/v2_suite.py "$EVIDENCE" "$PIN" --test-corruption
```

For a local run use the fresh output directory of `readiness/election_trial.py --run` and the suite digest printed by that command. Add `--tools "$BUILD" "$CLI" "$STOCK"` to rehash the original executables and plans. For suites containing the [reapplication probe](#rejection-on-reapplication) this also reruns both signed controls from the retained public inputs. The [offline checker](../readiness/v2_suite.py) verifies the manifest, compares the independent calculations and reruns the branch, boundary and relay checks. It also binds the source, observer patch and historical input files. It cannot establish which process ran, reconstruct the private network interaction, or independently authenticate the logs or the digest's publisher. The signed block controls test validation. Adoption and restart test recovery of the selected chain. These checks do not establish settlement.

## Independent ledger inputs

The [replay observer](../readiness/v2-replay.patch) extracts a second transcript from each first ticked Conway state in the run. It serializes the underlying set and mark snapshots with ledger binary version 10 before block application can change their inputs. The analyser writes the transcript only after successful validation. The honest node and its 34-byte extension are unchanged.

The [independent reader](../scripts/independent_ledger.py) decodes the two original credential maps. It rejects duplicate credentials and pool IDs, sums positive balances by delegation, uses each registration's own VRF hash and includes pools with delegators even if every balance is zero. It cross-checks the aggregate amounts and fractions against the snapshot summaries. The [pinned codec](https://github.com/jtranq/cardano-ledger/blob/3dda9d90611784ff3db012c375a184f548c2d898/libs/cardano-ledger-core/src/Cardano/Ledger/State/SnapShots.hs#L281-L339) has eleven pool fields and omits the derived total. The checker derives the denominator, compares every pool with the separately observed `nesPd` and mark distribution, and checks both proof algorithms against the observer digest and, on private networks, the signed field. Each opening gets seven negative controls. Both implementations still depend on the same underlying ledger transition and registration count. This comparison cannot detect a ledger bug that consistently corrupts all its source data.

The additional file `roots.bin.ledger` has one record per observed epoch. Each record contains a big-endian 64-bit slot and epoch followed by set and mark, each preceded by a big-endian 64-bit byte length. A resumed boundary must reproduce the entire record byte for byte. The checker rejects trailing records, wrong slots, swapped roles, truncated snapshots and inconsistent stake or registration data. It limits each diagnostic snapshot to 1 GiB. This is an offline reader limit. Budget for two snapshots per epoch plus framing, in addition to the database and ordinary transcript. Using the epoch 674 pair size for all 30 epochs would require about 5.33 GB of extra disk. These files stay out of the header and peer protocol.

### Private credential replay

The [first live observer run](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53150977522/job/164589846797) at `c170631` validated 365 immutable blocks on the winning branch through the first block of epoch one. It reconstructed three active and three forecast pool entries from 20 credentials per snapshot at each observation. The two implementations agreed on 12 openings and 84 rejections across the two observations. The restored boundary matched the cold run byte for byte. The [retained results](../results/qualification/private-credentials.json) include the two observer records, node and plan hashes, signed-header manifest, branch and relay summaries, artifact digest and six detected changes. The producer and both relays agreed on 158 blocks. The competing fork rolled back 68 blocks. Separate validators rejected both signed controls. The honest payment trial had 108 observed blocks.

Recheck with `RUN=53150977522`, `JOB=164589846797` and the [suite instructions](#rechecking-a-private-suite) at `c170631` while GitHub retains the archive. The job downloaded its own published archive before rechecking. To reproduce the report from the run logs, compare the two records after `Independent replay` with `ledger` in the retained results. The rechecked manifest follows `Checked private evidence`. Its SHA-256 and those of the two notice reports use UTF-8 JSON with two-space indentation, original key order and one final newline. This compact report does not replace the raw files.

**Coverage gap.** All four snapshots on that branch were byte-identical. The winning transactions returned funds to the enterprise wallet, so swapping roles would have been invisible on this particular history. The suite now also replays the payment trial from the relay's own immutable files, checks the change in forecast stake against the transfer of 100,000,000 lovelace and compares the changed forecast with the signed epoch-two active root. The second diagnostic replay ends on the first block of epoch one. The rest of the signed chain establishes promotion. Its cold and resumed inputs are retained in the `transfer` entry of `network.cbor.gz`. This change affects the test harness only.

### Mainnet epoch 674

The [recorded comparison](../results/qualification/ledger-674.json) used the 518,245,706-byte state after block 14,342,237 at slot 205977556 and its direct successor at slot 205977601. The child belongs to the same epoch. Both tables matched the independent [pool-summary walker](../scripts/stake.py) and the set matched the stored `nesPd`, including all fractions and VRF hashes.

| Snapshot | Credential rows | Registrations | Included pools | Zero balances |
| --- | ---: | ---: | ---: | ---: |
| Set | 1,291,811 | 2,878 | 2,809 | 150 |
| Mark | 1,291,180 | 2,876 | 2,807 | 148 |

One pool entered and three left the distribution. No continuing pool changed its VRF hash. Dropping zero-balance entries changed each root. Both Python algorithms agreed on 5,616 pool openings and the single transaction path and rejected 39,312 altered pool claims and five altered transaction claims. The combined digest is hypothetical. This one state outside epochs 640–669 supplies a codec and credential check only. It contributes no blocks to the full replay total.

Run the [fixture check](../readiness/v2_ledger_fixture.py) at the repository root with the pinned dependencies. The state and chunk hashes guard every fixed offset. If an archive has expired, use the matching local copy.

```sh
bucket=https://storage.googleapis.com/cdn.aggregator.release-mainnet.api.mithril.network/cardano-database
work=$(mktemp -d)
mkdir "$work/downloads"
curl -fsSL "$bucket/ancillary/mainnet-e674-i9537.ancillary.tar.zst" -o "$work/downloads/ancillary.tar.zst"
curl -fsSL "$bucket/immutable/09536.tar.zst" -o "$work/downloads/09536.tar.zst"
grep -E 'downloads/(ancillary|09536)\.tar\.zst$' fixtures.sha256 | (cd "$work" && sha256sum -c -)
tar --zstd -xf "$work/downloads/ancillary.tar.zst" -C "$work" ledger/205977556/state
python3 readiness/v2_ledger_fixture.py "$work/ledger/205977556/state" "$work/downloads/09536.tar.zst"
```

## Full validation replay

The [completed run](replay-evidence.md) applied all 638,103 blocks from the converted checkpoint in a single process. It compared every observer digest and checked 169,924 pool openings from 78,520,634 credential rows. A [second full run](replay-evidence.md#independent-control-from-the-unmodified-checkpoint) from the unmodified predecessor matched all six deterministic fields for every block. Both remain distinct from the native preparation procedure below.

The [revised CIP](https://github.com/jtranq/CIPs/blob/c94cc2cb3f04ece726448f1cd6c7baefdd6e8dcc/CIP-consensus-commitments/README.md#acceptance-criteria) explicitly includes pools that produced no blocks. Across 30 [reconstructed maps](../results/qualification/distributions.json), the sum of `pools` is 84,992 and the sum of `issuerPools` is 28,139. The difference is 56,853 entries, ranging from 1,873 to 1,944 per epoch. A pool active in two epochs counts twice. These counts come from the historical scan.

For a native run, first reconstruct **all** entries of both distributions from ledger data and compare the two complete maps, including VRF hashes. For every block check that its cold key identifies a positive stake pool with the matching active VRF hash. Compare the ordered issuer digest and distinct issuer count against the historical inputs and report `poolsWithoutBlocks` for each epoch. Require a valid opening and seven rejected mutations per entry in each map. Private runs may cover a partial epoch, so their counts describe just the observed blocks.

[The replay driver](../readiness/v2_replay.py) uses the pinned DB Analyser with a [diagnostic observer](../readiness/v2-replay.patch). The build links the honest node before applying the diagnostic patch. It restores the consensus checkout on exit. Only the separate analyser writes the transcript. Its observer runs after successful header and ledger application and receives the original block and its ticked pre-application ledger view. The analyser refuses reapplication mode. The ordinary activation predicate still rejects extra fields on mainnet. The observer computes a hypothetical digest in the supplied network domain without feeding it to chain selection.

Each binary record starts with the big-endian 64-bit slot and epoch and 32-byte digest. The first record of each epoch additionally carries current then forecast, each encoded as a 64-bit count and denominator followed by sorted 28-byte pool IDs, 64-bit amounts and 32-byte VRF hashes. At a boundary, recompute from cold state and compare with the promoted cache. Independently reconstruct transaction IDs from original body bytes, rebuild both trees, require forecast continuity and match every digest. The [analyser's file writer](https://github.com/jtranq/ouroboros-consensus/blob/0321b5ae88ea871e315998efb657fd3ceed42585/ouroboros-consensus-cardano/src/unstable-cardano-tools/Cardano/Tools/DBAnalyser/Analysis/BenchmarkLedgerOps/FileWriting.hs) uses tabs in `ledger.csv`. The final column label covers three Conway statistics. Join the rows one to one with the disk blocks in order. Check the slot, gap from the previous slot, encoded block size and transaction count. For a cold private run, the gap from origin is the first slot number. For a resumed run the gap starts at the checkpoint. Empty blocks must report zero transaction bytes and execution steps. The CSV omits the ledger application mode, so it cannot demonstrate full validation on its own. The analyser patch refuses reapplication. The [pinned benchmark](https://github.com/jtranq/ouroboros-consensus/blob/0321b5ae88ea871e315998efb657fd3ceed42585/ouroboros-consensus-cardano/src/unstable-cardano-tools/Cardano/Tools/DBAnalyser/Analysis.hs#L677-L803) validates the header and applies the block before the observer runs. Its clock excludes the observer and is unsuitable for qualifying production overhead.

The historical check also pins the predecessor, all 30 epoch tips, slot and transaction-count transcript, total block counts and the independently reconstructed epoch 640 root. The epoch 670 snapshot independently checks the final forecast, even though full replay stops after epoch 669.

The [first CSV integration trial at 1107577](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53141185379/job/164559073191) stopped in the Python checker at slot 1. The initial fixture assumed a zero first gap. The [pinned slot-count function](https://github.com/jtranq/ouroboros-consensus/blob/0321b5ae88ea871e315998efb657fd3ceed42585/ouroboros-consensus-cardano/src/unstable-cardano-tools/Cardano/Tools/DBAnalyser/Analysis.hs#L721-L723) returns the current slot at origin. The corrected fixture starts at slot 21, requires a first gap of 21, rejects zero and still requires a gap of 16 when resuming from 21 at slot 37. This correction only changes the evidence checker. The failed run did not reach the relay stage and supplies no qualification evidence.

### Native replay from epoch 674

The [two complete epochs and three transitions](mainnet-window.md) give a smaller test of the same full validation, observer and independent reconstruction path. The pinned native checkpoint uses the current ledger codec. The window begins after slot 205977556 and ends at slot 207100820. It is separate from the 30-epoch release criterion below.

### Predecessor codec experiment

The earlier [four-field consensus decoder](https://github.com/jtranq/ouroboros-consensus/blob/720ed9293cd3ebbc492c1de3488817c3ae55f910/ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Ledger/Ledger.hs) ends with `shelleyLedgerLatestPerasCertRound`. In the pinned 613,899,670-byte state that field is an empty optional value. The epoch 639 tip decodes to block 13,610,157 and the expected hash. The final 106,422 bytes are the HeaderState.

Run `python3 readiness/v2_history.py --state "$DB/ledger/191116786/state"` to repeat a byte-level check in memory. After checking the original SHA-256, the probe hashes a hypothetical envelope with byte 251 changed from `84` to `83` and byte 613,793,247 (`80`) omitted, using zero-based offsets. The resulting SHA-256 is `332b211d0a45ebf68127e87c3a78d885ac5405e1f92d6397a3dcfc69e384fe2a`. No snapshot is written. The 11.2.4 snapshot converter rejected this variant at the first live pool record. The [follow-up experiment](predecessor.md) also found incompatible mark, set and go wrappers and missing optional BLS fields. After the fixture-specific conversion, stock 11.2.4 validated 1,066 blocks from the converted checkpoint. Stock 11.1.0 validated the same blocks from the untouched checkpoint. Their six deterministic fields agreed for every block. Independent credential readers matched both complete election maps. This gives a [diagnostic path](predecessor.md#thirty-epoch-diagnostic) for the historical window. Native preparation remains necessary for the release study.

### Run on an admitted replay host

The archived state at slot 191116786 has the four-field Shelley layout (`82 02 84`) checked by the [snapshot walker](../scripts/stake.py). The [pinned decoder](https://github.com/jtranq/ouroboros-consensus/blob/0321b5ae88ea871e315998efb657fd3ceed42585/ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Ledger/Ledger.hs) calls `enforceSize "ShelleyLedgerState" 3` for version 2. That state file cannot be used directly as this analyser's starting snapshot. The discrepancy is in local disk serialization. It has no effect on the 34-byte header rule.

Use a disposable copy of the full mainnet ChainDB with immutable chunks **from genesis through epoch 669**, an empty ledger directory, and matching mainnet configuration and genesis files. Keep the original database untouched. The analyser can update database files. Build in a fresh directory on the same pinned toolchain. Use the repository's [dedicated Linux runner](../readiness/qualify.sh) with absolute paths, the unprivileged account and an unused pair of physical cores. The runner checks swap, CPU isolation, available memory and monitoring continuity.

```sh
bash devnet/build.sh "$BUILD" v2 --negative
"$PYTHON" readiness/v2_replay.py "$PREP" "$DB" --prepare "$BUILD" "$CONFIG"
sudo bash readiness/qualify.sh "$USER" "$CPUS" "$OUT" "$PYTHON" v2 "$DB" "$BUILD" "$CONFIG" "$PREP"
"$PYTHON" readiness/v2_replay.py "$OUT" "$DB"
```

The preparation command verifies the immutable predecessor and runs the pinned analyser from genesis with full ledger validation. Allow for the extra bootstrap cost. It requires a new native snapshot named `191116786_db-analyser` and hashes all its files, the log, executable and configuration. A partial snapshot at an earlier tip cannot satisfy the check. The analyser refuses fallback to reapplication from an older checkpoint. The monitored 30-epoch phase uses that exact snapshot. The final command independently rechecks an existing run. Keep the build plans, binaries, configuration, preparation directory, run receipt, host observations, ledger CSV, analyser log, observer trace, credential transcript and summary. The [paired study](statistics.md#reproducible-records) checks the original files again when linking its findings to this run. The observer adds exports and duplicate work. Its timings are unsuitable for measuring production overhead. The old epoch 639 state remains an independent reference for the first active root.

**Status**. The transcript reader matched a reconstruction from all 130 archived private headers and rejected truncation, extra data, a skipped record, a bad denominator, a changed pool ID and a changed digest. The live test compares a fresh private replay with one resumed from the last epoch-zero block. The first epoch-one digest and both complete pool tables must be byte-identical. The [converted-checkpoint run](replay-evidence.md) completed 30 epochs and reproduced the result from the downloaded archive. The available workspace has 16 GiB total memory against the replay protocol's 40 GiB available-memory minimum. Preparation from genesis and the 30-epoch replay on an admitted host remain unverified.
