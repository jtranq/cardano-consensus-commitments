# Reviewing the upstream changes

The [Ledger patch](../upstream/ledger.patch) and [Consensus patch](../upstream/consensus.patch) reconstruct the private v2 sources from two pinned IntersectMBO revisions. The [manifest](../upstream/manifest.json) records the base commits, complete Git trees and SHA-256 digests of both patches. The node itself is unchanged at `206291115de9cc2c6661827e60748468062f421b`. No patch activates commitments on mainnet or an existing public network.

| Project | Upstream commit | Changed files | Resulting Git tree |
| --- | --- | ---: | --- |
| [Cardano Ledger](https://github.com/IntersectMBO/cardano-ledger/tree/526942ec923cff341ade0560740e5f2834e582ee) | `526942ec` | 8 | `b301b61895dc07cf6d11155f483c7e0052805d82` |
| [Ouroboros Consensus](https://github.com/IntersectMBO/ouroboros-consensus/tree/88ae3dbc203891130b77247d9efd0f5606da1533) | `88ae3dbc` | 18 | `313c8dabcc5ae2029cf53bfc0228563ffed8c048` |

## Verify without a compiler

Use Bash, Git, GitHub CLI and Python 3.12 or newer. Run from the reference repository. The export directory must be new.

```sh
python3 -S upstream/verify.py --export "$EXPORT"
```

The [checker](../upstream/verify.py) fetches the pinned archives with GitHub CLI and reconstructs their complete Git trees in temporary directories. It verifies the base trees before applying either patch. For each patch, it checks the resulting tree, number of changed files and reverse application. It checks the Consensus module against [the exact v2 source](../devnet/v2/Commitment.hs). It also reverses the [codec change](../devnet/v2/ledger.patch) to the complete reference Ledger tree and reapplies it. Omit `--export` for a disposable check. The optional export contains patched source in `ledger` and `consensus`.

For an existing [v2 build](qualification.md#candidate-identity), start from the opposite side of the comparison. No download is needed.

```sh
python3 -S upstream/verify.py --build "$BUILD"
```

This mode reads the pinned reference commits by object ID, applies the codec change and module substitution used by the build in a temporary Git index, reverses each patch to the upstream tree, then reapplies and reverses it. It leaves the checkout and its real index unchanged. It checks committed sources. A modified worktree or a substituted executable needs separate provenance checks. The [full-size trial records](qualification.md#full-size-trials-on-one-build) bind the measured executable and Cabal plan.

Both upstream archives matched the complete Git trees on 1 January 2027. The Ledger result matched the pinned reference checkout after the [canonical field change](qualification.md#canonical-commitment-field). The Consensus result matched the pinned fork after substituting the one module. Comparing the recursive upstream and reference trees found exactly the 26 paths in the patches. No comparison of the default branches or newer releases is implied.

## Review boundaries

* **Ledger** owns the Praos header codec, KES signing input, transaction trie and the private support library. Check ten-field backward compatibility, definite eleven-field records, size accounting and malformed fields. The library also carries earlier experimental helpers. Removing unused exports or moving the package into a maintained component would produce a new candidate.
* **Consensus** selects the ledger view, checks presence and equality on application and reapplication, and owns forging, branch-local caches, snapshot restore and translation. Review the network and era predicate before any deployment. Private magic 20261228 is a test convention. The CIP requires agreement on the production activation era and the parent-derived rules. A header's claimed version cannot select its own validity rule.
* **Operations** should retain the pinned CLI, Cabal plans, build flags, protocol configuration, chain identity and trial records. The patches exclude the replay observer, incompatible producers and performance instrumentation. They are review inputs for the pinned revisions. No upstream submission, public activation or endorsement is implied.

The [qualification report](qualification.md) tracks outstanding testing. Any rebase, activation change or modification to the deployed code requires a fresh comparison and a qualification set tied to that release candidate.

## Optional streaming fold

The [follow-up patch](../upstream/forecast.patch) changes a single Consensus module on top of the original review patches. It keeps the existing cache, wire format, validation rule and private activation predicate. [Native measurements and a proof of tree equivalence](forecast-cost.md) motivate this trial. The optional build has its own identity. The original release evidence cannot qualify it.

The [checker](../upstream/verify.py) verifies the [extra tree and module digests](../upstream/forecast.json) and reverses this additional patch **before** exporting the original candidate. For independent inspection, use a fresh export as above and apply the follow-up explicitly.

```sh
git -C "$EXPORT/consensus" apply --check "$PWD/upstream/forecast.patch"
git -C "$EXPORT/consensus" apply "$PWD/upstream/forecast.patch"
```

For an executable trial, start with the full [combined candidate build](combined.md) using `V2_LATE_CONTROLS=true` and `--negative`. The [builder](../readiness/forecast/stream.sh) links `stream` and `stream-check`, checks plan equality and restores both upstream trees. The [mixed trial](../readiness/forecast_trial.py) runs a historical comparison, two private activations with the producer and relay swapped, three signed controls against the patched validator and two private traffic runs. Each traffic run uses 150,000 outputs and 2,875 pool registrations. The candidate workflow includes this trial with the `forecast_cost` input.

```sh
bash readiness/forecast/stream.sh "$V2"
python3 readiness/forecast_trial.py new-interop --run "$V2" "$CLI" "$STOCK_NODE"
python3 readiness/forecast_trial.py new-interop
```
