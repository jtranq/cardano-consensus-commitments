# Research format v0

A light client asks how much active stake a pool had at a particular block. A Merkle path answers that question only if the client already trusts the root. In this experiment a local replay supplies the reference root. No current Cardano rule, signature or header authenticates it.

## What the root means

Use the block’s original transaction order, the UTxO set after the block and the active Praos distribution for its epoch. The first block in a new epoch includes the epoch transition and that block’s transactions. The stake tree can be reused within an epoch. The block commitment still changes with the slot.

Let `H` be BLAKE2b with a 32-byte output. All tags are single bytes written in hexadecimal. Integers use unsigned 64-bit big-endian encoding unless specified otherwise. Concatenation is written `||`. Hash bytes and identifiers are raw bytes.

```text
H(00 || ASCII("cardano-commitments/v0") || network_magic || slot || epoch
     || transactions || utxo || stake)
```

A single inclusion proof requires the two other 32-byte roots in addition to its local path. A verifier must use the network, slot, epoch and root from the authenticated context. The example file contains all three proofs for convenience. A compact binary transport and the Cardano header encoding remain open.

## Transaction IDs and pool weights

Pair adjacent nodes from left to right. Carry an odd final node up unchanged. The top of an empty tree is an empty byte string. Index from zero.

| Field | Transaction IDs | Active stake |
| --- | --- | --- |
| Row order | Block body order | Ascending raw pool ID |
| Row value | 32-byte transaction ID | 28-byte pool ID followed by stake in lovelace |
| Leaf | `H(01 ‖ index ‖ value)` | `H(04 ‖ index ‖ value)` |
| Parent | `H(02 ‖ left ‖ right)` | `H(05 ‖ left ‖ right)` |
| Root | `H(03 ‖ count ‖ zero ‖ top)` | `H(06 ‖ count ‖ total ‖ top)` |

The denominator is the ledger’s total active stake in lovelace. The prototype requires a positive total, unique ordered pool IDs and exact agreement between the sum of the weights and that total. The pinned ledger exposes the active distribution as `nesPd`. The newer adapter reads `nesStakePoolDistrG`. A transaction inclusion claim covers the ID even if phase-two validation failed. It says nothing about execution success or witnesses.

The path is the leaf tag, count, total (zero for transactions), index and bottom-up siblings. A promoted odd node consumes no sibling. A verifier checks the claimed ordinal and total, derives the orientation at each level and rejects missing or trailing bytes.

## Unspent outputs

A key is the previous 32-byte transaction ID followed by its unsigned 16-bit big-endian output index. A record is `key || H(07 || output)`. The output uses the pinned Conway ledger’s `MemPack` encoding. This is a storage format. A CIP needs stable, independently implementable value encodings and rules for era transitions.

Route on the first 18 bits of the key, most significant bit first. A zero goes left. For each bucket concatenate its 66-byte records in ascending key order. The bucket hash is `H(08 || records)`, including `H(08)` for an empty bucket. Each parent is `H(09 || left || right)`. The UTxO root is the top parent. The optional export concatenates records in key order. It contains no output bodies, tree nodes, framing or history.

A path contains 18 sibling digests from the bucket upwards, followed by the entire bucket. The claimed key and output are separate. Check membership of the exact record on a record boundary and recompute the path. Bucket sizes depend on the workload. Outputs from one transaction share the same prefix. The measured maximum is not a protocol bound.

## Limits of the experiment

This is an offline cost model for one Conway window. Rewards, governance, registrations, VRF keys, epoch nonces and protocol parameters are outside the committed data. In particular the stake claim alone cannot authenticate a future Praos header. The prototype assumes a separately authenticated header chain with a chain selection and settlement policy.

A deployed design would need a consensus rule requiring nodes to recompute the root and reject mismatches. It would have to define which earlier authenticated information lets a client validate a new epoch’s header before relying on the root in that header. It would also need a stable ledger encoding, hard fork rules, resource bounds, rollback retention and proof availability. An operator could compute these roots today, but a client would still need an independent trust anchor.
