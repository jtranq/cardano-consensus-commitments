# Cardano Consensus Commitments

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

The research will measure the additional processing time, memory and storage required to maintain these commitments on mainnet workloads.
