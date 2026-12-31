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
