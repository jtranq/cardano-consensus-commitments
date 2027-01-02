# Operating a public activation rehearsal

**Planning status.** The [current node](combined.md) enables the extension only on the private magic 20261228 in Conway and Dijkstra. It is unsuitable for a public rollout. No public chain, operator quorum or activation epoch has been arranged. The steps below describe a dedicated testnet after agreement with maintainers and participating operators. These are operational recommendations. The [CIP](https://github.com/jtranq/CIPs/blob/c94cc2cb3f04ece726448f1cd6c7baefdd6e8dcc/CIP-consensus-commitments/README.md#acceptance-criteria) remains the source of acceptance criteria.

## Before choosing a date

1. **Ledger maintainers** should agree on the activating era, header CDDL and top-level transaction ID rules. Retain the 34-byte field, the existing body hash, the KES signing input covering the extension and existing size limits. Reproduce both accepted and rejected [signed examples](combined.md#recheck-the-record). Add the successor era's nested transactions, phase-2 failures and optional certificates to the cross-implementation corpus.
2. **Consensus maintainers** should specify activation from authenticated parent history and slot through the normal hard-fork machinery. Replace the private-only predicate and forced test transitions for the public build. Confirm that pre-activation peers agree until the boundary and that the client can identify an unsupported era. Check the [cache premises](cache.md) against the agreed ledger rules. Test cold recovery over the boundary, including skipped-slot lookups outside the history horizon.
3. **Node maintainers and network operators** should agree on network identity, public genesis and configuration hashes, starting ledger history, the allowed protocol versions, clock discipline, peer topology, workload schedule and who can pause a trial. Pin every source revision, binary, plan, overlay, CLI, build flag and instrumentation mode. A code change invalidates the earlier combined qualification set. Build independently and resolve differing identities before pooling observations.
4. **Independent observers** should publish verification commands, a signed digest of the input manifest, the candidate and control identities, expected era history and the starting chain point. Include an independent archive location and retention policy. The [combined run](combined.md) had a failed same-job archive lookup and short-lived storage. Test retrieval by a second operator before beginning the public trial.

Use fresh operational keys under each operator's control. Keep signing material, key paths, socket access and private endpoints out of reports. Use a separate state directory for every network and version under test. Never import private fixture keys, point a faulty producer at a public network, or change the magic on an existing deployment to activate this prototype.

## Collect comparable observations

Start with distinct producer, relay and observer operators on separate machines. Keep a non-producing legacy observer for compatibility. Choose production-representative link delays, pool sizes, stake churn, script diversity and sustained demand in advance. Record the accepted and rejected transactions, delayed submissions, resource peaks, missed slots, connectivity changes, database snapshots and catch-up rates. Use the [paired measurement plan](statistics.md) for performance claims. Accelerating slots can change processing pressure and reward timing.

The following read-only example uses the pinned CLI syntax for a Conway-era observer. Set `CLI`, `SOCKET`, `MAGIC` and `OUT` from the agreed deployment. Use a fresh directory for each sample. Confirm the supported query era on the public build. The pinned CLI cannot query Babbage stake snapshots in this fixture.

```bash
set -euo pipefail
mkdir "$OUT"
target=(--testnet-magic "$MAGIC" --socket-path "$SOCKET" --output-json)
"$CLI" conway query tip "${target[@]}" --out-file "$OUT/before.json"
"$CLI" conway query protocol-parameters "${target[@]}" --out-file "$OUT/params.json"
"$CLI" conway query stake-snapshot --all-stake-pools "${target[@]}" --out-file "$OUT/stake.json"
"$CLI" conway query tip "${target[@]}" --out-file "$OUT/after.json"
(cd "$OUT" && sha256sum before.json params.json stake.json after.json > SHA256SUMS)
```

On 2 January 2027 the commands above ran on an isolated one-pool Conway network with the [pinned stock node and CLI](qualification.md#full-size-upstream-fixture). Both tip files identified Conway, the protocol query returned 31 keys and the stake query returned one pool. All four file checksums verified. This tests the capture procedure only.

These calls are sequential. If the tip moved, retain the samples with their endpoints and use a ledger snapshot or point-specific query for a single-state comparison. Even matching tip samples cannot rule out an intervening rollback. Stake queries alone cannot supply per-snapshot VRF keys or independently reconstruct credentials. Keep the exact header and body bytes, native state, ledger inputs, validation events and selected point for each comparison.

## Decisions during the transition

| Observation | Action |
| --- | --- |
| Unexpected genesis, mismatched rules, different eligible stake or divergent pre-fork tips | Pause the rehearsal before activation. Reconcile the first differing chain point and each operator's manifest. |
| Last legacy block | Preserve the parent hash, slot, epoch, protocol state and a restorable checkpoint. Record the last observed tip on each legacy peer. |
| First block in the agreed era | Derive the era from the parent and slot. Require the field, verify signatures, recompute the three roots and compare the signed value before adoption. Require identical bytes and ledger state on upgraded nodes. |
| First block in the next epoch | Compare the prior forecast with the newly active distribution on that branch. Independently rebuild both maps including non-producing pools. Record key changes and check both proof implementations. |
| Switch to a competing branch | Restore the ancestor's cache or drop it. Compare the first recomputed roots and the eventual selected prefix. A valid signature does not settle either branch. |
| History lookup outside the supported horizon | Stop extending that view. Recover the intervening history through normal node synchronization or an independently authenticated checkpoint. Never extrapolate the era or promote a forecast across a gap. |
| Unexpected acceptance, incompatible upgraded tips or missing evidence | Pause production on the affected rehearsal network under the agreed incident plan. Preserve both histories, versions and logs. Identify the earliest differing input before attempting recovery. |

Exercise signed faults and deliberate network partitions in isolated replicas. After activation, downgrading a live producer can strand it on the legacy prefix. For recovery, restart an upgraded relay from the pre-fork checkpoint in a separate directory, validate forward and compare the recovered tip and both roots against independent peers. A conflicting result calls for maintainer review. A local database restore cannot reverse a network hard fork.

## Reporting

Publish the failed runs alongside the successful ones. Separate block validity, chain selection, settlement and service availability. Report the participating stake, operator independence, history covered, observed rollback depths and recovered chain points. Record every deviation from the agreed experiment. Require independent reproduction of the state and measurements before recommending mainnet activation. The CIP's 80% compatible-stake criterion concerns actual mainnet adoption. No private or public testnet count establishes it.
