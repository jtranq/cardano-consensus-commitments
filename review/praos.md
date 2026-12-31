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

## Limits and a possible next version

An eligible producer can sign a false forecast and extend it with its own alleged stake. An earlier opening prevents immediate self-authorization, but a sequence of signatures cannot prove that future ledger views are correct. Likewise two starting counter maps differing only for one issuer can give opposite decisions for the same v2 opening and signed header. Neither a fixed confirmation count nor a longer sequence of such headers resolves this circularity.

For a header-only checkpoint, consider a **new domain** over the existing transaction and election components plus a typed context digest. Bind the network genesis, slot, epoch, era, post-update nonces, counter dictionary root and current and safely forecast rule views with an explicit validity horizon. Use the parent hash for LAB to avoid hashing the header into itself. Preserve the single 32-byte digest and its 34-byte CBOR cost. Specify deterministic dictionary updates, proof formats, translation rules and the exact forecast horizon before activation. If a future rule is undecided, stop at the horizon. A context digest can bind a statement but cannot establish that the ledger produced it. Independent verification beyond the trusted horizon needs additional evidence of valid transitions or explicit trust in ledger-valid chain selection. No such new domain is active here.

Header validation is a predicate on one extension of one branch. Keep separate snapshots at intersections, including rule and counter state. Fork choice needs its own candidate validity, comparison, time and network assumptions. Settlement additionally needs an authenticated common-prefix argument and security parameters. This work neither chooses a winning tip nor establishes transaction validity, availability or finality.

## Standalone replay

Use Python 3.11+, the repository requirements and either Cardano libsodium with draft-03 support or stock libsodium with Ed25519 core functions. Run from the repository root.

```sh
python3 -m pip install -r requirements.txt
python3 scripts/praos_replay.py --export .work/praos
python3 scripts/praos.py .work/praos/checkpoint.cbor .work/praos/frames.bin \
  --digest a0fea3f3f75bd007e696582d82db6bfb56367df06a12b80ada499f933597c957
```

Export into a fresh directory. Only the producer reads the archived blocks and snapshot rows. The client reads one checkpoint and length-prefixed packets. The published digest pins this **test fixture**. A deployment must obtain its checkpoint digest independently. Neither path contacts Mithril. The standalone client only admits extended headers on private magic 20261228. The historical diagnostic is separate.

### Reference transport

Use canonical CBOR arrays and byte strings. Authenticate H(ASCII("cardano-commitments/praos-checkpoint/1") || 00 || checkpoint). The checkpoint is [configuration, exact header bytes, transaction root, current root, next root, [epoch nonce, evolving, candidate, last-epoch block nonce], [[issuer ID, counter], …]]. An empty byte string represents neutral. Supply a complete table. Configuration is [magic, genesis digest, start epoch, start slot of that epoch, epoch length, k, f numerator, f denominator, slots per KES period, KES evolutions, views]. The views array starts at the configured epoch and contains one [era name, enacted major, max header bytes, max body bytes] per epoch. This profile supports constant geometry, Conway major 9–10 and 0 < f ≤ 1/2. An unknown translation, missing view or epoch gap halts the stream. The [envelope predicate](https://github.com/jtranq/ouroboros-consensus/blob/0321b5ae88ea871e315998efb657fd3ceed42585/ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Protocol/EnvelopeChecks.hs) uses the ledger major. The producer's signed version selects serialization, not governance.

Each frame is a big-endian u32 length followed by [exact header bytes, stake, binary v2 pool opening, transaction root of child, new forecast or null]. Reuse the opposite digest and parent transaction root from state. Within one epoch, require null and reuse both distributions. At a direct boundary use role 1 and supply the new 32-byte forecast. The private client pins one immutable branch state at a time. Retain earlier states explicitly for rollback. This transport deliberately accepts a canonical subset of the node codec. The stock libsodium fallback verifies [draft-03](https://github.com/IntersectMBO/libsodium/tree/66f017f1/src/libsodium/crypto_vrf/ietfdraft03) with stricter point and scalar requirements. These are research constraints, not new consensus rules.

### Scope of the two archives

The private producer reconstructs the Shelley genesis digest from the original JSON serialization, checks the first header and exports the post-block checkpoint. The network fixture's go, set and mark snapshots provide openings. The separate [ledger trial](../readiness/election_trial.py) checks the payment and rotation. The 1,196-byte checkpoint plus 129 successor frames reach the recorded tip, crossing at slots 307 and 614.

The historical path checks the [archived epoch](../results/readiness/v2/summary.json) against the synthetic epoch 639 root. It uses [Koios epoch 640 parameters](https://api.koios.rest/api/v1/epoch_params?_epoch_no=640&select=epoch_no,nonce,protocol_major,protocol_minor,max_bh_size,max_block_size) as a pinned diagnostic input. The nonce is d4d63c8e6d044f2cafceeab6f0908020abf0284fc96fa97ee099a3a0d1d20ac1. It verifies all 21,444 original ten-field headers, including VRF and KES. Mainnet never signed the synthetic root. There is no pre-epoch counter map in this archive. The first observation for each of 964 issuers seeds its counter. Only the remaining 20,480 transitions check continuity. We observed 47 counter changes and 40 hot-key changes. Neutral initial accumulators exercise relative updates only. They cannot derive the historical next nonce. The diagnostic stops before epoch 641.

## Pinned differential test

```sh
bash devnet/build.sh "$PWD/.work/praos-node" v2 --negative
python3 scripts/praos_replay.py --oracle .work/praos-node/check-lifecycle
```

Use the native dependencies in the [build guide](reproduction.md). The v2 Candidate lifecycle job also runs this comparison on a freshly generated three-pool network including a payment and relay restart. The [oracle](../devnet/lifecycle/PraosOracle.hs) decodes exact header bytes and calls the pinned tickChainDepState and updateChainDepState for every row. Both implementations start with the same seed and issuer views. The oracle independently carries its counter table and nonces. It checks the issuer counter and five nonce fields after every step, with stale-counter and wrong-nonce controls. It receives only the relevant pool row for each lookup. This compares the Praos kernel separately from validation of ledger-derived inputs, CBOR envelope checks and branch selection.
