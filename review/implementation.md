# Implementation

## V2 election commitments

The [v2 build](../devnet/build.sh) uses the [frozen v1 candidate](#frozen-private-candidate) and replaces [one consensus module](../devnet/v2/Commitment.hs) in a dedicated checkout. The build restores that file on exit. The codec and signed field are unchanged. The parent hash domain, activation magic and distribution roots change. The two formats cannot share a private chain.

The ticked ledger supplies the current pool map and mark. Both include registered VRF hashes. The node caches two digests per branch and promotes the forecast only at a direct transition. Computing a new mark on the first block replaces v1’s incremental preparation. The [Python implementation](../scripts/election.py) constructs the same trees. The [standalone verifier](../scripts/verify_v2.py) checks a forecast against an earlier anchor. See the [trial](../results/benchmarks.md#forecasting-the-next-issuer) for coverage and limitations. The [streaming verifier](../scripts/praos.py) adds branch-local Praos validation. Its [checkpoint analysis](praos.md) separates header-derived and ledger-derived state.

## V1 transaction and active stake commitments

A producer must sign the root that a validator will derive from the same block and ledger state. The [v1 specification](../specification/v1.md) defines the bytes. The [private network tests](../results/benchmarks.md#signed-headers-on-a-private-network) exercise the new header and validation rule. Historical mainnet replay measures the cost of computing roots on blocks that lack this field.

The [full candidate check](reproduction.md#test-the-full-candidate) follows the active stake cache from genesis through block validation, rollback and restart. A node can compute the correct root even if it always discards the cache. The test therefore checks for a prepared successor after apply and reapply. It also tries a partial 20-pool preparation, a skipped epoch and a Babbage to Conway translation. It deliberately supplies the other branch's cache in the same epoch to check that the comparison detects stale stake.

## Source revisions

The [private node build](../devnet/build.sh) combines a [stock node revision](https://github.com/IntersectMBO/cardano-node/commit/206291115de9cc2c6661827e60748468062f421b), a ledger checkout for the header codec, a separate ledger checkout for the commitment library and a consensus fork. The [offline analyser](../scripts/build.sh) uses a different consensus release. Each range starts at the upstream baseline. Use the focused change to review the relevant code in isolation.

| Component | Baseline to research revision | Focused change | Check |
| --- | --- | --- | --- |
| Ledger header codec | [`526942e..4d36cc2`](https://github.com/jtranq/cardano-ledger/compare/526942ec923cff341ade0560740e5f2834e582ee...4d36cc26f1bd9542db73623119b2f80476ee0d35) | [`4d36cc2`](https://github.com/jtranq/cardano-ledger/commit/4d36cc26f1bd9542db73623119b2f80476ee0d35) | Header encoding and decoding |
| Commitment library | [`6392233..9c41433`](https://github.com/jtranq/cardano-ledger/compare/6392233cd10d35175775fa4839b7b1756c82d84d...9c414333f2e89983ae17d399ba921d9fc4216f9a) | [`ea75106`](https://github.com/jtranq/cardano-ledger/commit/ea75106906023027ca5a15cee87ac2d133967891) | [Root and proof vectors](../specification/v1.md#cross-language-check) |
| Consensus 5.5 private rule | [`88ae3db..b534566`](https://github.com/jtranq/ouroboros-consensus/compare/88ae3dbc203891130b77247d9efd0f5606da1533...b534566f5cb636fba9852e0e12ad8f34114e3585) | [`b534566`](https://github.com/jtranq/ouroboros-consensus/commit/b534566f5cb636fba9852e0e12ad8f34114e3585) | [Signed blocks](../results/benchmarks.md#what-changes-in-the-node) |
| Consensus 4.1 replay | [`c85b71d..720ed92`](https://github.com/jtranq/ouroboros-consensus/compare/c85b71d7e98c32fa95b4011a892ab910ffb4bb93...720ed9293cd3ebbc492c1de3488817c3ae55f910) | [`720ed92`](https://github.com/jtranq/ouroboros-consensus/commit/720ed9293cd3ebbc492c1de3488817c3ae55f910) | [Thirty epochs](../results/benchmarks.md#encoder-replay-results) |

The [review manifest](manifest.json) pins each build, its inputs and its evidence checks. Profile names match the build scripts. For example, `compact` tested recovery while `validate-compact` added timing markers. The [evidence table](../results/benchmarks.md#evidence-by-build) maps each verification command to the builds it checks.

## Protocol changes

The [codec](https://github.com/jtranq/cardano-ledger/blob/4d36cc26f1bd9542db73623119b2f80476ee0d35/libs/cardano-protocol/src/Cardano/Protocol/Praos/BlockHeader.hs) reads both layouts and signs the extended header body. The [derivation](https://github.com/jtranq/ouroboros-consensus/blob/b534566f5cb636fba9852e0e12ad8f34114e3585/ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Ledger/Commitment.hs) selects the ordered IDs and ticked distribution. [Forging](https://github.com/jtranq/ouroboros-consensus/blob/b534566f5cb636fba9852e0e12ad8f34114e3585/ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Ledger/Forge.hs) inserts the digest. [Block application and reapplication](https://github.com/jtranq/ouroboros-consensus/blob/b534566f5cb636fba9852e0e12ad8f34114e3585/ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Ledger/Ledger.hs) enforce equality and restore branch-local state. An implementation must maintain those behaviors across era transitions, snapshot recovery and rollbacks. A hard fork would replace the private network gate.

## Optional optimizations

The [transaction encoder](https://github.com/jtranq/cardano-ledger/commit/a8b7fab0d7562ef4df1800e7222a1d5aa86bd1ee) avoids retaining proof paths. The [stake cache](https://github.com/jtranq/ouroboros-consensus/commit/190331c15fd401472fcbb68a40034fde99bc68dd) prepares the next root incrementally on each branch. [Compact storage](https://github.com/jtranq/cardano-ledger/commit/ae4749768069cc88c9f10798fd8e04d6c91cdc58) and [fixed-width encoding](https://github.com/jtranq/cardano-ledger/commit/83081d14e3631a340ffd3ec38cf5abdfe635134e) reduce allocations. These are implementation choices.

## Serving proofs

A transaction proof needs a path from the ordered transaction IDs and the stake root for that block. A pool proof needs a path from the active distribution and the transaction root. A server answering historical queries must retain those paths or regenerate them from the original inputs or ledger replay. This storage choice is separate from the data needed to validate a block.

## Research tooling

The [historical replay adapter](https://github.com/jtranq/ouroboros-consensus/commit/c062c2ee68624a6302ebd224c1a244177267d5c0), [validation timers](https://github.com/jtranq/ouroboros-consensus/commit/13d4c632864fe207f94de1d3dc4bac398cf03837), [reward tracing](https://github.com/jtranq/cardano-ledger/commit/1b9b2ad0b4ff6af299258bd370cfe0d0a25ba11d) and [collector markers](https://github.com/jtranq/ouroboros-consensus/commit/bd36227894aef623a5c8ff76690a540fc0081772) measure experiments. They are outside the proposed node changes. The [negative producer](../devnet/build.sh) deliberately signs a root calculated with the wrong network magic. Use the named `honest` binary for normal private trials. The `incompatible` binary is only for rejection tests.

## Integrated comparison

The `upstream` and `integrated` builds use the same unmodified [cardano-node 11.2.4](https://github.com/IntersectMBO/cardano-node/commit/206291115de9cc2c6661827e60748468062f421b), package indexes and compiler settings. These are source builds. Neither includes a historical replay adapter, a modified rewards calculation or extra timing markers.

| Component | Unmodified sources | Candidate changes |
| --- | --- | --- |
| Ledger | [526942e](https://github.com/IntersectMBO/cardano-ledger/commit/526942ec923cff341ade0560740e5f2834e582ee) | [Codec and v1 library](https://github.com/jtranq/cardano-ledger/compare/526942ec923cff341ade0560740e5f2834e582ee...434efbc57b86c71cf40f9a9a40245ee3a13b3a4f) in one checkout. Includes the direct transaction root, compact stake accumulator and fixed-width encoding. |
| Consensus | [88ae3db](https://github.com/IntersectMBO/ouroboros-consensus/commit/88ae3dbc203891130b77247d9efd0f5606da1533) | [Private Conway rule](https://github.com/jtranq/ouroboros-consensus/compare/88ae3dbc203891130b77247d9efd0f5606da1533...24107227a664a68e50d61e3b8fb04f9f7fb6aa8a) with incremental stake preparation and branch-local recovery. |

Only the private Conway network with magic `20261224` requires the new commitment. The same candidate runs the legacy format on `20261225`. Comparing those runs measures activation within one build. Comparing the legacy format across binaries measures the effect of introducing the code while leaving the rule disabled.

The [forging diagnostic](../results/benchmarks.md#fixed-body-results) uses the same libraries. The `upstream-forge` and `integrated-forge` builds overlay the same four [DBSynthesizer files](https://github.com/jtranq/ouroboros-consensus/compare/88ae3dbc203891130b77247d9efd0f5606da1533...644b70988e41f6ec03fc03487af5f25f8f7bd50a) to control block contents and measure allocations. The production node has no dependency on the measurement code.

## Preparing active stake before forging

The `primed` build changes [consensus only](https://github.com/jtranq/ouroboros-consensus/compare/24107227a664a68e50d61e3b8fb04f9f7fb6aa8a...45d93882bddb530de3a2d762a5adb809b63cbe81). The integrated producer could first hash the active pool map while signing its first block. The revised node computes that digest after injecting genesis funds and stake, on entry to Conway and when decoding a ledger snapshot. The network magic comes from local configuration. Snapshot bytes and the consensus rule stay unchanged.

The cache belongs to the ledger state on the selected branch. Rolling back restores the ancestor’s cache. A completed successor digest can cross one epoch boundary. If preparation is incomplete or a transition skips an epoch the node still computes the active digest from the ticked state on demand. Startup and recovery now pay for work that a producer might otherwise do during forging.

## Matched relay validation

The [common driver](https://github.com/jtranq/ouroboros-consensus/compare/88ae3dbc203891130b77247d9efd0f5606da1533...2619fc23361330267c14e8897080c6cea93dd4a7) adds replay and slot selection to the database synthesizer. The build overlays four tool files in each checkout and restores them after compilation. `upstream-relay` and `primed-relay` use the same library revisions as `upstream` and `primed` respectively. The driver submits pre-signed blocks through ChainDB and timestamps ledger pushes, chain changes and validation on the RTS event clock.

Only `trace-relay` adds [commitment timers and partial-tree controls](https://github.com/jtranq/ouroboros-consensus/compare/45d93882bddb530de3a2d762a5adb809b63cbe81...73c6d4ef99c85735213330c810847d4c2eae3a14) and the [reward completion timer](https://github.com/jtranq/cardano-ledger/commit/1b9b2ad0b4ff6af299258bd370cfe0d0a25ba11d). The transaction-only and stake-only networks use distinct private network identifiers. They cannot produce evidence of conformance to the two-tree proposal. These tools and experimental network rules are excluded from the proposed node changes.

## Reducing allocation during validation

Both revised builds keep the same signed bytes, pool preparation budget and relay driver as `primed-relay`. The [consensus change](https://github.com/jtranq/ouroboros-consensus/compare/45d93882bddb530de3a2d762a5adb809b63cbe81...66f6aaac24f1a6429d021df9703d3cccef602ae2) folds the active pool map directly and avoids copying pool IDs and repacking transaction hashes.

The [first library revision](https://github.com/jtranq/cardano-ledger/compare/434efbc57b86c71cf40f9a9a40245ee3a13b3a4f...74b76fb6313c48a79fd1a6f2940d4d8a0a49274e) computes trie branches from contiguous ranges of transaction indices. It removes a table of encoded keys and uses the existing BLAKE2b provider directly. That revision (`ranges-relay`) increased allocation for single-transaction blocks. The [final revision](https://github.com/jtranq/cardano-ledger/commit/1ea0023867f39cb065daa8c77038aefff576539d) (`lean-relay`) reuses the fixed prefix for index zero in those blocks. The proof builder still constructs the full trie. Library tests compare the two paths across changes in CBOR index width.

## Matched Linux comparisons

The validation comparison builds `upstream-relay` and `lean-relay` with the same [measurement driver](https://github.com/jtranq/ouroboros-consensus/commit/2619fc23361330267c14e8897080c6cea93dd4a7). The control leaves the upstream consensus and ledger libraries unchanged. Both builds receive the same transaction bodies at the same slots. The signed headers differ because only one private network includes commitments.

The historical comparison builds the [upstream 4.1 analyser](https://github.com/IntersectMBO/ouroboros-consensus/tree/c85b71d7e98c32fa95b4011a892ab910ffb4bb93) separately. The [replay adapter](https://github.com/jtranq/ouroboros-consensus/compare/720ed9293cd3ebbc492c1de3488817c3ae55f910...8fcd4f7715ef88dd921a7947e12b74096c64152d) uses the same optimized library revision as the private 5.5 validator. It mirrors the direct pool fold and transaction ID extraction. The older snapshot decoder permits replay from epoch 640. The adapter computes roots after application. The historical blocks contain no commitment field and cannot exercise the new rejection rule.

## Combined private node

The `lean` profile builds the full node from the same three source revisions as `lean-relay`. It omits the replay driver. [Consensus 66f6aaa](https://github.com/jtranq/ouroboros-consensus/commit/66f6aaac24f1a6429d021df9703d3cccef602ae2) includes stake preparation at startup and snapshot restore, folds active pool weights directly and reuses ledger transaction IDs. [Ledger 1ea0023](https://github.com/jtranq/cardano-ledger/commit/1ea0023867f39cb065daa8c77038aefff576539d) includes the private header codec, dense transaction ranges and the single-transaction optimization. The node remains at [11.2.4](https://github.com/IntersectMBO/cardano-node/commit/206291115de9cc2c6661827e60748468062f421b). The review checker verifies the shared pins.

Run `bash devnet/build.sh "$PWD/.work/review-build/lean" lean --negative` for the full node and its separate invalid producer. Only the latter uses a different network identifier in the signed root. Historical replay still requires the older snapshot decoder. Its results cannot establish the network performance of this node.

## Zero active stake candidate

The `zero` profile keeps the same node as `lean`. The [library change](https://github.com/jtranq/cardano-ledger/compare/1ea0023867f39cb065daa8c77038aefff576539d...3dda9d90611784ff3db012c375a184f548c2d898) separates the sum in the commitment from the nonzero denominator used by the ledger. The [consensus change](https://github.com/jtranq/ouroboros-consensus/compare/66f6aaac24f1a6429d021df9703d3cccef602ae2...f92b616a34b2836c4b1fb121663a68400754fd48) uses that rule for both active and prepared distributions. The [lifecycle check](../devnet/lifecycle/ZeroStake.hs) builds empty, all-zero and one-lovelace distributions using ledger functions and checks the resulting roots against a separate encoding. No performance claim transfers to this profile.

## Frozen private candidate

For a recent restore, 179 replayed blocks prepare 2,864 of 2,875 pools. Rehashing the entire map discards almost a full epoch tree. The [consensus changes](https://github.com/jtranq/ouroboros-consensus/compare/f92b616a34b2836c4b1fb121663a68400754fd48...0321b5ae88ea871e315998efb657fd3ceed42585) in `resume` keep that prefix on the branch and fold the last eleven active pools on demand. Ticking alone does no hashing. The [recovery benchmark](../results/benchmarks.md#recovering-partial-stake-preparation) compares each result with a fresh derivation.

The node and ledger revisions are identical to `zero`. On the private network, Dijkstra inherits the [v1 rule](../specification/v1.md#version-selection-and-compatibility). Translation rebuilds the active cache from the translated state. See the pinned [ledger rules](https://github.com/jtranq/cardano-ledger/blob/3dda9d90611784ff3db012c375a184f548c2d898/eras/dijkstra/impl/src/Cardano/Ledger/Dijkstra/Era.hs) and [translation](https://github.com/jtranq/cardano-ledger/blob/3dda9d90611784ff3db012c375a184f548c2d898/eras/dijkstra/impl/src/Cardano/Ledger/Dijkstra/Translation.hs). This is a research activation rule. Mainnet remains unchanged.

The [historical adapter](https://github.com/jtranq/ouroboros-consensus/compare/8fcd4f7715ef88dd921a7947e12b74096c64152d...4ab42fe05ef280dbdba01415d42d92fb2ff5c68f) in `aggregate-replay` shares the commitment library and the prefix rule. Its two new modes replace per-block exports with one count and digest. It still needs Consensus 4.1 to read the old snapshot. Its results cannot qualify the private 5.5 node.
