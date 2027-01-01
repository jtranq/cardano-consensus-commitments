# When is the v2 cache equivalent to a fresh computation?

For a branch whose ledger views obey the laws below, reusing the two roots produces the same commitment as computing them from the ticked state on every block. The [symbolic checker](../formal/cache.py) proves this for a hand translation of the private candidate. It checks the [CIP cache rule](https://github.com/jtranq/CIPs/blob/c94cc2cb3f04ece726448f1cd6c7baefdd6e8dcc/CIP-consensus-commitments/README.md#header-and-validation) independently of any particular distribution size, slot trace or rollback depth.

## Reproduce

Run from the repository root with Python 3.11 in a disposable environment.

```sh
python3 -m venv /tmp/ccc-model
/tmp/ccc-model/bin/python -m pip install -r formal/requirements.txt
/tmp/ccc-model/bin/python formal/cache.py --check results/qualification/cache-model.json
```

Z3 4.13.4 found satisfiable premises for all 17 obligations, then found each negated conclusion unsatisfiable under its premises. Four deliberately broken controls were satisfiable. The checker fails on timeout, unknown, unsatisfiable premises, a changed result or changed source hashes. The [record](../results/qualification/cache-model.json) binds the model, the [commitment module](../devnet/v2/Commitment.hs) and both [review patches](upstream.md). A source change still needs manual review of the translation before updating the record.

## What must hold in the ledger

Write `(a,b)` for the active and mark distribution roots of a parent at ledger epoch `p` **after** any translation. Write `(x,y)` for the roots after the tick to ledger epoch `e`. The model quantifies over all such values and these premises.

1. The caller selects the correct parent and supplies its own cache or no cache. A branch identifier or ancestry proof does not live in the cache. Snapshot decoding may drop the pair. When primed, it uses the decoded or translated ledger state.
2. Ledger epochs are nondecreasing Word64 values. If `e = p`, the pair stays fixed. If `e = p + 1`, then `x = b`. A larger jump places no constraint on either root. The signal for crossing an epoch is independent of these equalities.
3. Block application preserves the ticked epoch and both distribution inputs. The transaction root comes from the final body. The producer, validator and cold reference use the same authenticated network, slot, era rules and ledger inputs.

The pinned [Conway NEWEPOCH rule](https://github.com/IntersectMBO/cardano-ledger/blob/526942ec923cff341ade0560740e5f2834e582ee/eras/conway/impl/src/Cardano/Ledger/Conway/Rules/NewEpoch.hs#L155-L189) copies the previous mark distribution into `nesPd` at a direct successor. [Dijkstra uses that rule](https://github.com/IntersectMBO/cardano-ledger/blob/526942ec923cff341ade0560740e5f2834e582ee/eras/dijkstra/impl/src/Cardano/Ledger/Dijkstra/Era.hs#L201). [Block application](https://github.com/IntersectMBO/cardano-ledger/blob/526942ec923cff341ade0560740e5f2834e582ee/eras/shelley/impl/src/Cardano/Ledger/Shelley/LedgerState/NewEpochState.hs#L96-L124) preserves the snapshots, epoch and active distribution. Recheck these premises at each new era. A future intra-epoch change to a committed input would require invalidation or fresh computation.

## Induction and failure cases

The invariant at each stored ledger version is an empty cache or a complete pair for exactly its epoch and roots. A promoted entry is transient.

| Step | Source operation | Reason the invariant survives |
| --- | --- | --- |
| Genesis, restore or translation | `primeShelleyStakeRoot`, `decodeShelleyTransition` | Empty or recomputed using the new ledger version. No equality across translation is necessary. |
| Tick | `applyChainTickLedgerResult`, `promote`, `roots` | Only a matching complete predecessor can promote. It supplies the active root alone. An unexpected signal may cost computation. Epoch tags prevent stale reads. |
| Forge | `derive` | Active and mark inputs equal cold inputs, so identical arguments reach the same opaque digest function. |
| Apply or reapply | `applyHelper`, `prepare` | The body must pass its selected validation mode. Exact equality of optional fields includes absence. Success installs the new complete pair when enabled. Failure yields no new version. |
| Rollback | Restore an ancestor or discard the cache | By induction the earlier version satisfies the same invariant. Descendant roots are irrelevant. |

The solver checks both field presence and digest equality, gaps, stale tags and the maximum epoch guard. The four controls expose the consequences of reusing a removed branch at the same epoch, promoting across a gap, losing the direct successor law or accepting a missing commitment. In the first case the old and new branches may even share the active root. A different forecast suffices for divergence. The [live fork trial](qualification.md#competing-forecasts) exercises branch choice separately.

## Scope and remaining obligations

This proof establishes equivalence to the cold computation **at the ledger epoch supplied**. It does not establish that the ledger epoch agrees with the candidate slot in every possible history. In particular, the pinned rule above advances only at a direct successor. The [lifecycle probe](../devnet/lifecycle/Main.hs) compares a single chain tick from genesis to an epoch-two slot with normal replay to the same slot. A skipped ledger epoch constructed by hand alone cannot establish the behavior of a node after a long outage.

Digest values are opaque. The proof uses only the fact that equal inputs to a function give equal outputs. It assumes no injectivity and makes no claims about cryptography, CBOR decoding, consensus selection, settlement, replay of an untrusted body or software outside the model. The private activation predicate is an input to the equivalence argument. Public activation requires a separate agreed rule. Trusted reapplication stops on a mismatch. This model represents that as no successor and makes no claim about process recovery from that stop.
