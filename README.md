# Cardano Consensus Commitments

There is a strong argument for consolidating transaction, ledger state and consensus state commitments under a single hierarchical Merkle root in each Cardano block header.

In [preliminary benchmarks](STORAGE.md) across 13,535 mainnet blocks, maintaining the UTxO commitment accounted for approximately 98% of the time spent computing and maintaining all three commitments. The UTxO index also required additional memory and storage. The computational cost of transaction and epoch stake distribution commitments was comparatively negligible.

**Given the implications for node operators across the network, we believe the UTxO commitment warrants separate consideration and should not be a prerequisite for introducing the other two commitments.** A hierarchical commitment structure could accommodate all three while allowing their adoption to proceed independently.

A light client should be able to [verify a pool’s share of active stake](https://github.com/cardano-foundation/CIPs/pull/1377) without replaying the ledger or trusting the node that supplies the answer.

This research project explores a tentative Cardano Improvement Proposal (CIP) for a single hierarchical Merkle commitment in each block header. Full nodes would validate the root. A light client with an authenticated header could verify a proof from any of the three subtrees.

```text
                     commitment_root
                            │
        ┌───────────────────┼───────────────────┐
        │                   │                   │
  transactions         ledger_state      consensus_state
        │                   │                   │
      Tx IDs              UTxOs         Stake distribution
                          Rewards       Pool registrations
                          Governance    Epoch parameters
```

Each subtree could be maintained independently.

- The **transaction subtree** would commit to each block’s ordered transaction IDs.
- The **ledger state subtree** would update incrementally as nodes apply transactions and process epoch transitions.
- The **consensus state subtree** would update as its inputs change. Nodes could reuse the active stake distribution throughout the epoch it governs.

## Transaction and stake prototype

The [second experiment](PAIR.md) places an ordered transaction trie and the active stake distribution under one root. It compares four configurations on 51,770 mainnet blocks spanning three epoch boundaries. It uses [CIP-0178](https://cips.cardano.org/cip/CIP-0178) as the starting point for the trie. The node encoding and the shared parent are research choices.

Computing both commitments took 2.55 seconds alongside 326.47 seconds of ledger work. Median transaction and stake proofs were 456 and 441 bytes. Whole-process timing varied too much to estimate a synchronization penalty.

The [private network experiment](DEVNET.md) adds this root to the signed Praos header. The validator rejected both a missing root and a correctly signed but incorrect root. The field adds **34 bytes per block**. The [two-header example](DEVNET.md#check-two-headers-without-running-a-node) lets you check the change in active stake across an epoch boundary.

Current mainnet headers do not authenticate this root. The [replay instructions](REPRODUCE.md#transaction-and-stake-comparison) cover the independent reference, inclusion proofs and rollback measurements.

The [Linux replay](PILOT.md) matched all 638,103 commitments across 30 consecutive mainnet epochs. Computing the transaction and stake roots added 0.20% and 0.45% to full replay time in two paired trials. Validation p99 rose by about 0.16 ms in each. Peak RSS rose by 0.76% in one pair and fell by 4.25% in the other.

**The prototype has yet to establish mainnet readiness.** In the [seven-node pilot](WAN.md) across Japan, Canada and Italy, the independent verifier reproduced all 1,533 signed commitments. At equal block counts, median cold synchronization took 3.48% and 3.91% longer. Both pairs exceeded the proposed latency and memory limits on some nodes.

The [stake preparation experiment](ISOLATION.md) and its [Linux repeat](LINUX.md) identified persistent memory and latency concerns. On a [fixed block schedule](SCHEDULE.md) a compact stake cache reduced median peak RSS overhead from 2.52% to 1.35%. Some comparisons still exceeded the original memory, validation and synchronization limits. All 72 fresh peers recovered the expected tip and stake root on simulated links.

In the [longer synchronization trial](LONG-SYNC.md) 36 fresh peers downloaded 8,194 blocks each. Both commitments added about 0.70% to network traffic. The time estimates depended on which identical baseline we used. The 1% synchronization target remains unproven.

The [Linux repeat on separate physical cores](SYNC-LINUX.md) recorded no swap activity or CPU throttling. Median synchronization overhead was +0.05% and +0.76%. Four of twelve individual comparisons exceeded 1%. On the longer link the median absolute difference between identical baselines was 0.995%.

The [longer three-host trial](WAN-LONG.md) measured median synchronization changes of −0.03% in the UK and +5.76% in Japan. The independent verifier reproduced all 4,414 live commitments. Forging stayed within the limit in the completed planned pair. Validation and observer memory exceeded their limits. The second control ended on competing tips.

The [validation follow-up](VALIDATION.md) found that the UK relay's p99 gap persisted on apparent chain extensions away from the reward deadline. In four local six-node trials the independent checker reproduced all 1,753 commitments. The cause of the distributed delay remains unresolved.

In [36 Linux replays with fixed arrivals](FORK-REPLAY.md) all 4,680 branch switches selected the expected tip. With fewer timing markers the validation thread allocated 3.27% more. Two of six pairs still exceeded the 1 ms p99 limit from the first ledger push.

## First prototype

The [experimental ledger package](https://github.com/jtranq/cardano-ledger/tree/4df1acf4d21a5e6cea92176bdcd04521ef3c4cfb/experimental/commitments) computes the three roots. The [consensus adapter](https://github.com/jtranq/ouroboros-consensus/tree/001bd30eded9f3736a7cf61659145612ff680ac4) measures them in `db-analyser`. For the published mainnet replay we used the [release-compatible adapter](https://github.com/jtranq/ouroboros-consensus/tree/99d6c1cea40313237b0c44112fdc46fb60d07b2d) to read the node 11.2.4 snapshot.

This version covers ordered transaction IDs, unspent outputs and active pool weights. It computes the commitment offline. Current Cardano headers do not authenticate these roots. The diagram includes longer-term research goals.

The [first benchmark](BENCHMARKS.md) covers 1,024 mainnet blocks across epochs 674 and 675. See the [format and trust assumptions](FORMAT.md) and [reproduction instructions](REPRODUCE.md).

The [UTxO comparison](UTXO.md) measures the cost of updating sorted buckets in memory or storing their contents on disk. All four variants produced the same roots for every block. The [persistent replay](STORAGE.md) extends the test to 13,535 mainnet blocks and measures compaction, rollback and restart with ledger validation enabled.

To check the published pool, transaction and output proofs against the final replay root, run the following with Python 3.

```sh
python3 scripts/verify.py results/example.json --root 2f623c6390784db86a6af953b012319bec51f3b6d66702b5829d640984336fa3
```
