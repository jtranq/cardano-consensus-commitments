# Private activation rehearsal

The [CIP](https://github.com/jtranq/CIPs/blob/c94cc2cb3f04ece726448f1cd6c7baefdd6e8dcc/CIP-consensus-commitments/README.md) makes the parent chain and candidate slot authoritative for header format. The [live trial](../readiness/v2_activation.py) forces two transitions on disposable private magic 20261228. The candidate activates at the first Conway block and retains the extension in Dijkstra. These era names describe a private test configuration. Production activation still requires agreement on an era, transaction rules, header CDDL and deployment plan.

| Epoch | Ledger era | Upstream fields | Candidate fields | Required observation |
| ---: | --- | ---: | ---: | --- |
| 0 | Babbage | 10 | 10 | Legacy and candidate peers follow the producer. Save a pre-activation snapshot. |
| 1 | Conway | 10 | 11 | Restore the relay from Babbage. Check the first commitment. Submit one 100 ADA transfer to a delegated address. |
| 2 | Dijkstra | 10 | 11 | Spend the Conway change in a second 100 ADA transfer. Check the new forecast. |
| 3 | Dijkstra | 10 | 11 | Check that the preceding forecast is the active root. Compare the relay's final distributions. |

The trial uses 240 slots per epoch, 70 ms slots, one pool, security parameter 12, and an initial genesis protocol major version of 8. The hard-fork test configuration fixes the Conway and Dijkstra epochs to 1 and 2. All traffic is on loopback. The pinned CLI rejected a Babbage stake-snapshot query in the initial experiment. The checker now derives the initial weights from funded credentials and delegations and compares them with the first observed Conway distribution. Later comparisons use the full nodes' reported weights. Rewards affect the mark, so the net stake change cannot be attributed solely to the payment.

## Stock control

Two stock trials with one payment matched 386 and 357 blocks. The snapshots were at slots 1 and 3. A third trial added a second payment spending the Conway change in Dijkstra at slot 501 and matched 376 blocks. A fourth trial with new keys produced the [archived control](../results/qualification/activation-stock/summary.json). Both nodes matched 377 blocks. The relay restored a snapshot at slot 1. The payments appeared at heights 145 and 253. The first blocks in the four epochs were at slots 1, 241, 480 and 724. The first header in each epoch carried protocol version `[12, 0]`. The same version appeared before and after both transitions. The block's position in authenticated era history must determine the required fields. Inferring the era from that version would give the same answer for all four observations.

The upstream control never signs a v2 commitment. Its calculated digests test the inputs and the checker. To check the original block bytes, install libsodium and the [Python dependencies](../requirements.txt) and run the following from the repository root.

```sh
python3 readiness/v2_activation.py results/qualification/activation-stock
python3 -m unittest discover -s readiness -p test_qualification.py -k Activation
```

## Candidate and negative controls

Use a fresh [v2 build](qualification.md#candidate-identity) and the pinned upstream node and CLI from the [capacity check](qualification.md#full-size-upstream-fixture). Choose unused output directories. The negative build links the ordinary candidate first and produces separate test executables. The stock control only needs the last command.

```sh
bash devnet/build.sh "$BUILD" v2 --negative
python3 readiness/election_trial.py "$EVIDENCE" --run "$BUILD" "$CLI" "$STOCK"
python3 readiness/v2_activation.py "$ACTIVATION" --run "$BUILD/honest" "$CLI" --stock "$STOCK" --suite "$EVIDENCE/suite.json"
python3 readiness/v2_activation.py "$ACTIVATION" --suite "$EVIDENCE/suite.json"
python3 readiness/v2_activation.py "$CONTROL" --run "$STOCK" "$CLI"
```

* The `early` fixture adds the commitment to Babbage. The candidate must reject the first block and remain at origin.
* The stock producer retains the ten-field form after the boundary. The candidate must accept the Babbage prefix and reject the first Conway block.
* The `incompatible` fixture hashes the forecast root again. The candidate must reject its first Conway block despite a present field of the correct size.

Each case requires an exact header hash, a matching commitment error, the selected parent and the full accepted prefix. The positive trial separately records the last observed tip of a legacy relay. A stalled legacy peer is an interoperability observation. It says nothing about chain settlement. The [workflow](../.github/workflows/candidate.yml) runs the rehearsal with the private suite's validator, plan and CLI and checks downloaded evidence against the same manifest.

The [first candidate run](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53216064547/job/164795655166) stopped in a separate skipped-epoch diagnostic before reaching the live activation trial. The sequential path reached epoch two. The probe tried to tick from genesis directly to slot 612 in the 300-slot private suite. Its genesis history ended at slot 300. [Ledger wraps the history error](https://github.com/IntersectMBO/cardano-ledger/blob/526942ec923cff341ade0560740e5f2834e582ee/libs/cardano-ledger-core/src/Cardano/Ledger/BaseTypes.hs#L805-L815) in an internal exception. The diagnostic expected the unwrapped error.

The [corrected probe](../devnet/lifecycle/Main.hs) checks the [same epoch information as the hard-fork combinator](https://github.com/IntersectMBO/ouroboros-consensus/blob/88ae3dbc203891130b77247d9efd0f5606da1533/ouroboros-consensus/src/ouroboros-consensus/Ouroboros/Consensus/HardFork/Combinator/Ledger.hs#L202-L207) before ticking. The sequential lookup must succeed. An out-of-range direct lookup is recorded as such. If in range, the ledger epoch must match the slot and the cache must be cold. No block is offered for adoption on the direct path. This diagnostic cannot prove that a live node accepts a skipped epoch.

## Signed candidate

In the [combined trial](combined.md) the upgraded relay restored a Babbage snapshot at slot 1. Both upgraded nodes agreed on 374 blocks. The legacy peer followed exactly 117 blocks and stopped at the Babbage tip. This observation covers one peer and this forced transition only.

| Epoch | Era | First slot | Blocks | Signed body fields |
| ---: | --- | ---: | ---: | ---: |
| 0 | Babbage | 1 | 117 | 10 |
| 1 | Conway | 242 | 124 | 11 |
| 2 | Dijkstra | 481 | 124 | 11 |
| 3 | Dijkstra | 720 | 9 | 11 |

The first header of every epoch again carried `[12, 0]`. The signed format followed the parent history. The Conway transfer appeared at height 127. The Dijkstra spend of its change appeared at height 248. Both independent proof implementations agreed. The three negative producers used distinct private chains. The early field was rejected at slot 12 with no accepted block. The missing and incorrect first Conway fields were rejected at slot 240 after 119 and 121 valid Babbage blocks respectively. Run the [offline check](combined.md#recheck-the-record) to verify the ten retained signed examples.

The separate epoch gap probes found slots 621, 4817 and 4816 outside their respective genesis history horizons. All three sequential paths reached epoch two. No direct tick result was available. Preserve the requirement to rebuild on a genuine gap and stop checkpoint verification outside authenticated history. The observations support retaining the current 34-byte encoding and using the authenticated parent history to determine the format.

## What the offline reader checks

Pass `--vectors` when reading the trial to export public block examples and single-pool stake amounts. The [example checker](../readiness/activation_vectors.py) can verify the four first blocks, the link between the final Babbage block and first Conway block, both payments and the three signed negative controls without retaining an entire chain. These samples cannot establish the intermediate ancestry, ledger derivation of the supplied amounts, snapshot restore or observed rejection by another process. The workflow retains the full archive for 14 days.

The reader checks parent hashes, block numbers, candidate slots, era tags, issuer keys, operational certificate signatures and counters, KES periods and signatures, canonical fixture headers and the 34-byte expansion. It verifies the transaction IDs from the original Conway and Dijkstra body bytes and confirms the source, value and delegated output. It checks every signed commitment, two independent proof implementations at each active boundary, the exact relay prefix and snapshot point, and forecast promotion.

Babbage and Conway bind four separately encoded body components. The pinned [Dijkstra codec](https://github.com/IntersectMBO/cardano-ledger/blob/526942ec923cff341ade0560740e5f2834e582ee/eras/dijkstra/impl/src/Cardano/Ledger/Dijkstra/BlockBody/Internal.hs#L119-L121) hashes one memoized body. Its [encoding](https://github.com/IntersectMBO/cardano-ledger/blob/526942ec923cff341ade0560740e5f2834e582ee/eras/dijkstra/impl/src/Cardano/Ledger/Dijkstra/BlockBody/Internal.hs#L184-L204) contains top-level transactions and optional Leios and Peras certificates. In this fixture, a submitted Dijkstra transaction has three fields and its [in-block encoding](https://github.com/IntersectMBO/cardano-ledger/blob/526942ec923cff341ade0560740e5f2834e582ee/eras/dijkstra/impl/src/Cardano/Ledger/Dijkstra/Tx.hs#L523-L533) has a fourth validity flag. Both use the [body ID](https://github.com/IntersectMBO/cardano-ledger/blob/526942ec923cff341ade0560740e5f2834e582ee/libs/cardano-ledger-core/src/Cardano/Ledger/Core.hs#L671-L672). This trial covers zero or one simple transaction in a successor block. Nested transactions, certificates and script failures require additional interoperability tests. All 377 archived stock headers passed the signature checks. Changing the KES leaf signature or the certificate counter in each of the four epochs caused rejection. The live nodes also check VRF eligibility and apply ledger rules. The archive reader alone cannot authenticate a chain or verify the origin of an event log.

## Deployment boundary

No public network was changed. The [public rehearsal plan](public-rehearsal.md) calls for a dedicated network identity, agreed transition rules, public genesis and configuration hashes, distributed producer and relay operators, controlled key custody, rollback and recovery procedures, and independently retained records. Never reuse the disposable keys or select the format from a peer's advertised version. Keep the [mainnet qualification gates](qualification.md) separate from this rehearsal.
