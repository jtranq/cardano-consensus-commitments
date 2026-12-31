# Continuous Praos verification from one checkpoint

## What a checkpoint must authenticate

Scope is post-translation Praos in Conway. Let the checkpoint be **after** an accepted block, including its exact signed header. Authenticate the checkpoint as a whole, including the chain-dependent state. A header hash authenticates only the header. V2 alone cannot authenticate arbitrary state attached to it.

| Input | At bootstrap | After bootstrap |
| --- | --- | --- |
| Chain and position | Network and genesis identity, era history, trusted header bytes, hash, height and slot | Hash the exact previous header, require its successor height and a strictly later slot. Derive epoch from the trusted schedule. |
| Pool view | Open the checkpoint's current and forecast roots with its transaction digest | Verify each issuer's cold key hash, VRF key hash and rational weight **against an earlier root**. Keep both roots fixed within the epoch. Promote the forecast at the boundary. The new forecast needs a ledger-validity assumption or proof. |
| Randomness | Current epoch, evolving and candidate nonces, and last-epoch block nonce, with neutral distinguished from a digest | Tick first. The LAB nonce is derivable from the checkpoint header's **parent**, then each subsequent parent. The prior epoch nonce is extra state for Peras, unused by these Praos checks. |
| Operational certificates | Complete issuer-counter map, or authenticated dictionary with membership and absence proofs | Check cold delegation, KES validity period, exact signed body and counter, then update that issuer only. Retain history across pool churn. |
| Rules | Epoch boundaries, active slot coefficient, randomness window, KES period length and evolution limit, codec, supported versions, header and body limits | A header reports its own version and sizes. It cannot authorize parameter enactment, a hard fork or a different epoch schedule. Stop at the end of authenticated coverage. |

For a generic checkpoint these inputs suffice for the scoped header predicate, conditional on correct ledger views. Special checkpoints can compress state. Before the freeze, candidate equals evolving **if** this epoch has already contributed an eligible update. At a known epoch end one can precompute the next tick. Do not infer either condition from a missing suffix. A counter map may be replaced by a root plus proofs against that fixed checkpoint and a branch-local overlay of subsequent writes. Default zero requires authenticated absence and membership in the current distribution.

## Ordering from the pinned implementation

Follow [tick, update and reupdate](https://github.com/jtranq/ouroboros-consensus/blob/0321b5ae88ea871e315998efb657fd3ceed42585/ouroboros-consensus-protocol/src/ouroboros-consensus-protocol/Ouroboros/Consensus/Protocol/Praos.hs#L435-L534). Write H for BLAKE2b-256 and mix(a,b) for H(a || b) with neutral as identity.

1. At a direct boundary set epoch nonce to mix(candidate, **old** last-epoch block nonce), then save old LAB as last-epoch block nonce. Carry evolving forward. V2 provides no issuer proof for a skipped epoch's successor.
2. Check the envelope and prior issuer opening. For KES period p = floor(slot / slotsPerKESPeriod), require start ≤ p < start + maxKESEvo. Verify the issuer signature on hot key || u64(counter) || u64(start), then Sum6KES at p − start. The [pinned counter check](https://github.com/jtranq/ouroboros-consensus/blob/0321b5ae88ea871e315998efb657fd3ceed42585/ouroboros-consensus-protocol/src/ouroboros-consensus-protocol/Ouroboros/Consensus/Protocol/Praos.hs#L606-L685) permits the current number or its immediate successor, with Word64 arithmetic. It does not pin a hot key for an unchanged counter.
3. Verify the [VRF input and range extension](https://github.com/jtranq/cardano-ledger/blob/3dda9d90611784ff3db012c375a184f548c2d898/libs/cardano-protocol/src/Cardano/Protocol/Praos/VRF.hs) using H(u64(slot) || epochNonce). Bind the 64-byte output to its proof. Apply the ledger's fixed-point leader test to H("L" || output) and the proven stake fraction.
4. Mix H(H("N" || output)) into evolving. Copy the result to candidate only when slot + randomnessWindow **<** firstSlotNextEpoch. Set LAB from the signed parent hash. Publish a new branch state only after all checks pass.

## Parameter enactment and era changes

The [mainnet and private rules](../scripts/praos_replay.py) use 2160 and 15 for k, 1/20 and 1/2 for f, giving [randomness windows](https://github.com/jtranq/cardano-ledger/blob/3dda9d90611784ff3db012c375a184f548c2d898/eras/shelley/impl/src/Cardano/Ledger/Shelley/StabilityWindow.hs) of 172,800 and 120 slots. Mainnet uses 129,600 slots per KES period and 62 evolutions. The private network uses 10,000 and 60. Neither requires an update message on every block. The activated ledger major and size limits are different. Bind them to the epoch before admitting a child. A single epoch 640 ledger major of 10 coexists with header versions including 11.0. The private producer even signs 12.0 in a Conway run. Treating the advertised version as a hard-fork trigger would reject valid evidence.

The [TPraos to Praos translation](https://github.com/jtranq/ouroboros-consensus/blob/0321b5ae88ea871e315998efb657fd3ceed42585/ouroboros-consensus-protocol/src/ouroboros-consensus-protocol/Ouroboros/Consensus/Protocol/Praos.hs#L753-L788) carries counters and nonces across the change in VRF rules. A Conway checkpoint avoids reconstructing that translation. [Babbage to Conway and Conway to Dijkstra](https://github.com/jtranq/ouroboros-consensus/blob/0321b5ae88ea871e315998efb657fd3ceed42585/ouroboros-consensus-cardano/src/ouroboros-consensus-cardano/Ouroboros/Consensus/Cardano/CanHardFork.hs#L672-L746) retain Praos but translate the ledger and prime the stake cache again. Babbage cannot supply a v2 forecast in this experiment. Dijkstra support in the node does not establish that a Conway opening still describes the translated view. The client halts at either unsupported boundary. A translation adapter would need an authenticated activation point, translated parameters and evidence of distribution continuity or a replacement root for the first issuer. No live hard fork is claimed.

## Limits and a possible next version

An eligible producer can sign a false forecast and extend it with its own alleged stake. An earlier opening prevents immediate self-authorization, but a sequence of signatures cannot prove that future ledger views are correct. Likewise two starting counter maps differing only for one issuer can give opposite decisions for the same v2 opening and signed header. Neither a fixed confirmation count nor a longer sequence of such headers resolves this circularity.

For a header-only checkpoint, consider a **new domain** over the existing transaction and election components plus a typed context digest. Bind the network genesis, slot, epoch, era, post-update nonces, counter dictionary root and current and safely forecast rule views with an explicit validity horizon. Use the parent hash for LAB to avoid hashing the header into itself. Preserve the single 32-byte digest and its 34-byte CBOR cost. Specify deterministic dictionary updates, proof formats, translation rules and the exact forecast horizon before activation. If a future rule is undecided, stop at the horizon. A context digest can bind a statement but cannot establish that the ledger produced it. Independent verification beyond the trusted horizon needs additional evidence of valid transitions or explicit trust in ledger-valid chain selection. No such new domain is active here.

One concrete research encoding would use fixed u64 values, a one-byte nonce variant (00 neutral, 01 followed by the digest otherwise) and distinct domains. Keep the existing v2 transaction and election digests. Let rules bind the current and finalized next views, geometry, activation point and validity horizon. Sort counters by raw issuer ID. For the full-table variant hash the count followed by (28-byte ID, u64 issue) pairs. A sparse tree supporting authenticated absence would need a separate version.

```text
counters = H(14 || count || pairs)
context  = H(15 || genesis || era || H(rules) || epochNonce || evolving
                || candidate || lastEpochBlockNonce || counters)
root     = H(00 || ASCII("cardano-commitments/context-draft") || magic || slot || E
                || 01 || transaction_root || 02 || elections || 03 || context)
```

The context is post-header, including the current certificate issue and VRF contribution. Neither the KES signature nor the resulting header hash is an input. A full node could compute these values before signing. An otherwise unchanged opening needs one extra 32-byte sibling. This sketch does not specify a deployable codec or constrain future mainnet activation. Without a header-only bootstrap requirement the separate checkpoint digest already suffices for these fields, so v2 can stay byte-for-byte unchanged.

Header validation is a predicate on one extension of one branch. Keep separate snapshots at intersections, including rule and counter state. Fork choice needs its own candidate validity, comparison, time and network assumptions. Settlement additionally needs an authenticated common-prefix argument and security parameters. This work neither chooses a winning tip nor establishes transaction validity, availability or finality.

## Standalone replay

Use Python 3.11+, the repository requirements and either Cardano libsodium with draft-03 support or stock libsodium with Ed25519 core functions. Run from the repository root.

```sh
python3 -m pip install -r requirements.txt
python3 scripts/praos_replay.py --export .work/praos
python3 scripts/praos.py .work/praos/checkpoint.cbor .work/praos/frames.bin \
  --assume-valid-forecasts --digest a0fea3f3f75bd007e696582d82db6bfb56367df06a12b80ada499f933597c957
```

Without `--assume-valid-forecasts`, the verifier checks issuer eligibility only through the checkpoint's following epoch. On the supplied stream it stops at slot 614 before trusting an issuer distribution first advertised after the checkpoint. The flag allows the second transition **conditionally**. It never disables proof, signature, nonce, continuity or rule checks.

Export into a fresh directory. Only the producer reads the archived blocks and snapshot rows. The client reads one checkpoint and length-prefixed packets. The published digest pins this **test fixture**. A deployment must obtain its checkpoint digest independently. Neither path contacts Mithril. The standalone client only admits extended headers on private magic 20261228. The historical diagnostic is separate.

### Reference transport

Use canonical CBOR arrays and byte strings. Authenticate H(ASCII("cardano-commitments/praos-checkpoint/1") || 00 || checkpoint). The checkpoint is [configuration, exact header bytes, transaction root, current root, next root, [epoch nonce, evolving, candidate, last-epoch block nonce], [[issuer ID, counter], …]]. An empty byte string represents neutral. Supply a complete table. Configuration is [magic, genesis digest, start epoch, start slot of that epoch, epoch length, k, f numerator, f denominator, slots per KES period, KES evolutions, views]. The views array starts at the configured epoch and contains one [era name, enacted major, max header bytes, max body bytes] per epoch. This profile supports constant geometry, Conway major 9–10 and 0 < f ≤ 1/2. An unknown translation, missing view or epoch gap halts the stream. The [envelope predicate](https://github.com/jtranq/ouroboros-consensus/blob/0321b5ae88ea871e315998efb657fd3ceed42585/ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Protocol/EnvelopeChecks.hs) uses the ledger major. The producer's signed version selects serialization, not governance.

Each frame is a big-endian u32 length followed by [exact header bytes, stake, binary v2 pool opening, transaction root of child, new forecast or null]. Reuse the opposite digest and parent transaction root from state. Within one epoch, require null and reuse both distributions. At a direct boundary use role 1 and supply the new 32-byte forecast. The private client pins one immutable branch state at a time. Retain earlier states explicitly for rollback. This transport deliberately accepts a canonical subset of the node codec. The stock libsodium fallback verifies [draft-03](https://github.com/IntersectMBO/libsodium/tree/66f017f1/src/libsodium/crypto_vrf/ietfdraft03) with stricter point and scalar requirements. These are research constraints, not new consensus rules.

### Scope of the two archives

The private producer reconstructs the Shelley genesis digest from the original JSON serialization, checks the first header and exports the post-block checkpoint. The network fixture's go, set and mark snapshots provide openings. The separate [ledger trial](../readiness/election_trial.py) checks the payment and rotation. The 1,196-byte checkpoint plus 129 successor frames reach the recorded tip, crossing at slots 307 and 614.

### Recovering the historical starting state

The [historical archive](../results/readiness/v2/summary.json) contains the predecessor, stake rows and 21,444 ten-field headers. For the missing Praos state we recovered the final 106,422 bytes of the SHA-256-pinned epoch 639 ledger state from [Amaru](https://pub-b844360df4774bb092a2bb2043b888e5.r2.dev/mainnet/index.json). This [unchanged CBOR suffix](../results/praos/epoch639.cbor) contains the era history, tip and chain-dependent state, including all 3,391 counters. It takes 105,901 bytes to re-encode just the counter map. No issuer needs a counter inferred from its first header. The original state digest is the same one used by [the existing extractor](../readiness/election_snapshot.py). A pinned test input is not a production trust anchor.

Re-extract from a local state file, or obtain it from the archive below. This step is optional. The ordinary replay uses only the small checked-in suffix. The extractor is specific to the pinned state and checks both hashes before emitting bytes.

```sh
python3 scripts/praos_checkpoint.py < "$DB/ledger/191116786/state" | cmp - results/praos/epoch639.cbor
# Alternative source, 1.56 GB compressed
set -o pipefail
point=191116786.dc0ddf012ab72b81a89f2a4c2f8047e4bb829b2e49ad61e00eca10ff446c4f55
curl -fsSL "https://pub-b844360df4774bb092a2bb2043b888e5.r2.dev/mainnet/$point.tar.zst" \
  | zstd -dc | tar -xOf - "$point/state" | python3 scripts/praos_checkpoint.py \
  | cmp - results/praos/epoch639.cbor
```

The diagnostic checks the suffix's slot, height, tip and LAB against the original epoch 639 predecessor. It computes the first epoch nonce before verifying slot 191116802. After the last verified header a prospective tick computes the next nonce. The two published [epoch 640](https://api.koios.rest/api/v1/epoch_params?_epoch_no=640&select=epoch_no,nonce,protocol_major,protocol_minor,max_bh_size,max_block_size) and [epoch 641](https://api.koios.rest/api/v1/epoch_params?_epoch_no=641&select=epoch_no,nonce) values are offline comparison targets. Neither seeds the calculation. The experiment assumes the recorded mainnet schedule and limits. It authorizes no epoch 641 issuer.

| Epoch | Computed nonce |
| --- | --- |
| 640 | `d4d63c8e6d044f2cafceeab6f0908020abf0284fc96fa97ee099a3a0d1d20ac1` |
| 641 | `6147d6eb5afd4a425cfb37272d29560556834971e65f919671d2486e66984c18` |

Every one of the 964 issuers was present in the initial counter table. All 21,444 counter checks pass, including first appearances. Comparing successive observations per issuer within epoch 640 gives 47 counter changes and 40 hot-key changes. A changed counter need not imply a different hot key. **Mainnet never signed the synthetic root.** The diagnostic authenticates membership relative to that reconstructed value, using the original signatures and header hashes without rewriting any header.

## Pinned differential test

```sh
bash devnet/build.sh "$PWD/.work/praos-node" v2 --negative
python3 scripts/praos_replay.py --oracle .work/praos-node/check-lifecycle
```

Use the native dependencies in the [build guide](reproduction.md). The v2 Candidate lifecycle job also runs this comparison on a freshly generated three-pool network including a payment and relay restart. The [oracle](../devnet/lifecycle/PraosOracle.hs) decodes exact header bytes and calls the pinned tickChainDepState and updateChainDepState for every row. Both implementations start with the same nonces, counters and issuer views. The oracle independently carries its counter table and nonces. It checks the issuer counter and five nonce fields after every step, with stale-counter and wrong-nonce controls. It receives only the relevant pool row for each lookup. This compares the Praos kernel separately from validation of ledger-derived inputs, CBOR envelope checks and branch selection.

## Rejection and fork tests

Run `python3 scripts/test_praos.py -v` or `python3 scripts/check_review.py --evidence v2-praos`. These tests compare the deterministic measurement fields with the [saved runs](../results/praos/replay.json). The verifier rejects incorrect checkpoint digests, stale roles, trailing siblings, malformed frames, wrong roots, wrong issuer keys, altered VRF output or proof, insufficient stake, invalid certificate signatures, expired and premature KES periods, invalid Sum6 paths and signatures, stale and skipped counters, wrong ancestry and epoch gaps. The freeze tests straddle the strict cutoff. Unsupported eras, unknown rules and excessive sizes fail closed.

The [signed fork tests](../scripts/test_praos.py) use deterministic test-only cold and Sum6 keys. They reuse genuine VRF certificates at their original slots and nonces. One branch advances the counter and rotates the hot key. The competing sibling keeps the original counter. Cross-branch children fail and replay from the retained ancestor reproduces the other tip. The 130-block archive is also replayed from five rollback points spanning both transitions. A synthetic boundary changes the registered VRF key and the authenticated ledger rules. The old key fails even with a fresh valid KES signature.

**Negative result.** Two correctly signed siblings with different forecasts both satisfy the header predicate when given matching openings. The same malicious change fails the full node's ledger check in the [signed negative trial](../results/readiness/v2/summary.json). Separately, changing only the checkpoint counter from 0 to 1 reverses acceptance of an otherwise identical valid counter-0 child. These examples explain the default stop and the need for state authentication. They provide no evidence for preferring either sibling.

## Measurements

Three sequential Python passes on one shared Linux x86-64 host, CPython 3.12.14, pure Python cbor2 5.6.5 and stock libsodium 1.0.18. Use the [replay command](#standalone-replay) without export to obtain a fresh sample. Repeat three times. The [raw JSON](../results/praos/replay.json) records host details and each run. Latency rows are medians of the three per-run statistics.

| Quantity | Private v2 | Mainnet epoch 640 diagnostic |
| --- | ---: | ---: |
| Successor headers | 129 | 21,444 |
| Timed validation total | 0.118 s | 17.055 s |
| Per-header p50 / p95 | 793 / 1,490 µs | 713 / 1,110 µs |
| Peak traced Python bytes | 11,109 | 609,538 |
| Signed header bytes | 113,955 | 18,429,135 |
| Proof payload per step | 97–129 B | 321–417 B |
| Total proof payload | 12,577 B | 8,704,740 B |
| Framed bytes | 128,340 | 27,391,203 |
| Average application bandwidth | 2,612.8 B/s | 63.4 B/s |

Times sum perf_counter_ns intervals around packet decoding, membership, header verification and state advancement. They exclude extraction, proof construction, transport, checkpoint acquisition, oracle execution and allocation tracing. Historical measurements reuse the fixed synthetic anchor. Private measurements additionally open every child commitment. The private p95 ranged from 1.28 to 4.18 ms on this shared machine. These exploratory samples do not qualify node performance.

A separate tracemalloc pass reconstructs the checkpoint and retains one branch tip. Report the maximum observed peak. We traced all three private passes and the third mainnet pass. Tracing excludes prebuilt inputs, interpreter baseline, native allocations, and any rollback history. Mainnet also holds the precomputed synthetic anchor and rules outside the measured interval. Process RSS and proof-serving costs are outside these figures. The complete mainnet map makes the earlier first-observation estimate inapplicable.

Proof payload counts binary paths and the stake as a fixed u64. Private packets also carry a transaction digest and, on a boundary, the next digest. The historical diagnostic reuses both anchor digests and sends no child openings. Framed bytes count actual CBOR integers, wrappers and length prefixes, excluding bootstrap and network protocol overhead. Divide by 614 × 0.08 seconds and 432,000 seconds respectively. For the same epoch with v2 headers and fresh openings, project 27,391,203 + 21,444 × (34 + 34 + 1) + 33 = **28,870,872 bytes**, or **66.8 B/s**. The terms are the signed extension, encoded transaction digest, null placeholder and first-frame forecast replacing null. This is a size model only. It assumes unchanged production and no retries or forks.
