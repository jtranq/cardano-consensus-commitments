# A block commitment to transactions and active stake

A light client wants to check the amount delegated to a pool without downloading every pool's stake. It also wants to check a transaction ID against the same block header. A single new 32-byte digest can support both queries. **The mainnet replay computes this digest offline.** A [private network experiment](DEVNET.md) adds it to signed Praos headers. Current Cardano mainnet headers do not authenticate it.

```text
                 commitment_root
                 /             \
       transactions           consensus_state
         ordered IDs          active pool weights
```

This version limits consensus state to the active stake distribution. It requires no UTxO commitment or secondary output database. Validating nodes still need their ordinary ledger state. A node can discard the block trie after validation and keep only the stake root. Serving proofs is separate. An operator can keep the epoch tree or rebuild it from the corresponding distribution. Rebuilding a transaction proof requires the ordered IDs for that block.

## What the measurements support

**Computing both roots took 2.55 seconds alongside 326.47 seconds of ledger work across 51,770 mainnet blocks.** That is 0.78% of the ledger timer. The experiment supports testing these two commitments in a private network without requiring a UTxO commitment first. It does not establish a 0.78% network synchronization penalty.

### Full validation

| Configuration | Ledger timer | Commitment timer | Median commitment | p95 commitment | p99 commitment |
| --- | ---: | ---: | ---: | ---: | ---: |
| Disabled | 325.35 s | n/a | n/a | n/a | n/a |
| Transaction trie | 329.05 s | 0.80 s | 12 µs | 40 µs | 75 µs |
| Active stake | 329.87 s | 1.43 s | 22 µs | 58 µs | 94 µs |
| Both and parent | 326.47 s | 2.55 s | 38 µs | 106 µs | 182 µs |

The combined run spent 4.12 ms on the initial stake tree. At the three epoch crossings, the combined timer recorded 20.26 ms, 4.53 ms and 5.16 ms respectively. The corresponding ledger operations took 3.87 s, 4.64 s and 5.72 s. Between crossings the analyser still reads the epoch from the applied state and consults the stake cache. The timer includes work forced by accessing that state. It cannot isolate the time to hash the leaves.

| Configuration | Wall time | CPU time | Peak RSS | Peak macOS footprint | Median ledger + commitment | p95 ledger + commitment |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Disabled | 456.20 s | 431.23 s | 4.79 GB | 17.57 GB | 3.21 ms | 20.01 ms |
| Transaction trie | 449.80 s | 445.93 s | 4.51 GB | 13.32 GB | 3.20 ms | 20.15 ms |
| Active stake | 473.45 s | 446.37 s | 4.94 GB | 17.07 GB | 3.27 ms | 20.34 ms |
| Both and parent | 428.78 s | 429.43 s | 4.17 GB | 13.47 GB | 3.22 ms | 20.21 ms |

There was one full replay per configuration, in the order both, disabled, transactions, stake. Whole-process results include snapshot loading, garbage collection, ledger database operations and benchmark output. The per-block columns sum the two timers before computing percentiles. Decimal units are used throughout.

Memory pressure and swapping were substantial on this laptop. The combined process finished faster than the disabled one. The observed spread exceeds the direct commitment cost. These runs cannot show a speedup or reliably quantify extra RAM or end-to-end synchronization time. They also exclude block relay, header serialization, forging deadlines and validation of a received root against a candidate header.

### Isolated measurements

Eight fresh processes per configuration replayed the same decoded transaction IDs and four distributions. The starting mode rotated each round. The medians below cover the entire 51,770-block loop. Input parsing, the initial stake tree and CSV writing are outside the loop timer. Allocation counts include initialization and benchmark samples. Each process retains its input trace and output samples, so RSS here includes the benchmark itself.

| Configuration | Median loop | Median allocated | Median process peak RSS |
| --- | ---: | ---: | ---: |
| Disabled | 5.92 ms | 13.26 MB | 93.29 MB |
| Transaction trie | 324.73 ms | 847.50 MB | 214.07 MB |
| Active stake | 18.55 ms | 59.58 MB | 96.58 MB |
| Both and parent | 378.36 ms | 1,088.85 MB | 234.03 MB |

The isolated stake loop only rebuilds the tree three times. Its shorter duration illustrates why an estimate from pre-extracted data alone misses the cost of reading the live ledger. A separate forced-GC measurement kept the same trace reachable throughout. One packed stake tree added about 179 KB of live heap. Two consecutive epoch trees together added 372 KB. Retaining the largest transaction trie alongside them added another 181 KB. These are measurements of retained objects, not process memory limits.

### Proofs and rollback

| Claim | Opened and verified | Median size | p95 size | Maximum size | Median verification |
| --- | ---: | ---: | ---: | ---: | ---: |
| Transaction ID at an index | 297,109 | 456 B | 871 B | 1,465 B | 3 µs |
| Pool weight in an epoch | 11,240 | 441 B | 441 B | 441 B | 7 µs |

The verifier checked every transaction and each pool once per epoch against the combined root. Proof sizes include the other subtree's digest. Transaction paths include the transaction ID in the leaf. Pool paths exclude the 36-byte claimed row. Neither number includes the authenticated header, request or transport framing. The benchmark opened proofs from trees already in memory. Pool openings had a median of 1 µs. Median transaction opening time fell below the clock's 1 µs resolution.

The rollback experiment kept the parent cache and reapplied each epoch crossing 20 times. The median times were 3.55 ms, 3.94 ms and 3.79 ms. All 60 reapplications reproduced the original root. A separate test restores the same ancestor before following two synthetic forks with different weights. The timing covers rebuilding the commitment from decoded inputs. It excludes chain database rollback, ledger recovery and fetching a competing fork.

### Operator implications

A root payload of 32 bytes per block adds 1,656,640 bytes over this window before serialization and networking overhead. The prototype writes no persistent commitment index. It still needs normal ledger storage. Proof providers can regenerate the current epoch's tree from the active distribution. To serve historical weights after the state is pruned, they would need retained distributions, earlier ledger snapshots plus replayable blocks, or another source of historical inputs. The 2,813 raw ID and amount pairs in epoch 672 occupy 101,268 bytes before metadata or indexing.

The [private network experiment](DEVNET.md) tests incorrect roots, competing branches across an epoch boundary and snapshot recovery. It measures forging and relay latency under a fixed heap limit.

## Workload and controls

The comparison uses 51,770 consecutive Conway blocks from mainnet slots `205200008` through `206246905`. This covers the end of epoch 672, both complete epochs 673 and 674, and the first 512 blocks of epoch 675. The blocks contain 297,109 transaction bodies. There are 7,579 empty blocks and the busiest has 212 transactions. All modes use the same 351,308,890 block bytes.

The Consensus 4.1 analyser starts at slot `205199980` with the original snapshot decoder. It fully applies the headers and blocks. Each enabled mode measures the computation after block application and before CSV output. The transaction timer includes collecting the ordered IDs. The stake timer includes extracting and hashing weights at epoch changes. The first stake tree is timed separately at startup. The disabled control runs the same analyser with the hook turned off. These are single-process offline measurements on an Apple M5 with 16 GB of RAM and one GHC capability.

A second implementation in Python hashes each original CBOR transaction body and computes the roots from two snapshot files. The combined Haskell replay agreed with that implementation on all 51,770 blocks. A separate Consensus 5.5 replay starting from the later snapshot agreed on the last 13,535 blocks. The second snapshot is never injected into the long replay.

The [reproduction steps](REPRODUCE.md#transaction-and-stake-comparison) pin the inputs and source revisions. See the [machine-readable results](results/pair/summary.json) and [per-block timings](results/pair/timings.csv.gz).

## What a verifier would trust

Under a future protocol rule a producer would include the digest in the signed header. A validating node would derive the ordered transaction IDs and the active Praos distribution for the block's epoch, including any epoch transition, and reject an incorrect digest. A light client would need the applicable protocol version and an independently authenticated, sufficiently settled header on the intended network. It would derive the slot and epoch from that context.

An inclusion proof only establishes consistency with that digest. Accepting an unauthenticated header from the proof server would let it choose both the root and the answer. The proposed stake tree omits VRF keys, nonces, operational certificates and protocol parameters. It cannot by itself authenticate the next epoch's headers. A transaction ID proves inclusion of a body hash. It does not establish script success or the presence of an unspent output.

## Research encoding v1

Use BLAKE2b-256 for `H`. Tags are single bytes written in hexadecimal. Network magic, slot and epoch are unsigned big-endian 64-bit integers. Roots are raw 32-byte digests.

```text
H(00 || ASCII("cardano-commitments/v1") || network_magic || slot || epoch
     || 01 || transactions || 02 || active_stake)
```

This is a different domain from the [three-subtree experiment](FORMAT.md). A future protocol version could assign additional tags, define a new domain and preserve the existing subtrees. The protocol would select exactly one layout at each slot. No reserved null digest or operator choice of branches is required. The 32 bytes are the root payload alone. Header serialization, block size limits and activation still need specification.

### Transaction subtree

[CIP-0178](https://cips.cardano.org/cip/CIP-0178) proposes a dedicated header field for a Merkle Patricia trie over transaction IDs. We use its ordered indices, raw 32-byte transaction IDs, empty root and recommended rule of always hashing children. We place the transaction root below a shared parent. The node tags and nibble representation below are experimental choices. The measurements describe this implementation and do not establish byte compatibility with a future CIP implementation.

Encode each zero-based index as a shortest-form CBOR unsigned integer. Expand the bytes into high then low nibbles. The keys are prefix-free. Use canonical definite-length CBOR arrays with the following layouts. Each path is a byte string containing one byte per nibble.

```text
empty      []
branch     [0, [child_0, ..., child_15]]
extension  [1, path, child]
leaf       [2, path, tx_id]
```

A child is the 32-byte hash of its encoded node. An absent branch child is CBOR null. A branch consumes one nibble and has at least two children. An extension consumes the longest common nonempty prefix of multiple keys. A leaf holds all remaining nibbles, possibly none. The empty root is `H(80)` in hex notation. For an opening send the 32-byte stake root and the CBOR nodes from root to leaf. The verifier checks the parent, every hash and the entire requested key and value.

### Stake subtree

Use the ledger's active pool distribution (`nesPd`). Sort by raw 28-byte pool ID. The amounts and total are integer lovelace. Use the [v0 binary tree](FORMAT.md) with leaf `H(04 || index || pool_id || amount)`, ordered pair `H(05 || left || right)` and root `H(06 || count || total || top)`. The index, count, total and amount use the same 64-bit encoding as the parent. Promote an odd final node unchanged. A pool opening carries the 32-byte transaction root followed by `04 || count || total || index` and the necessary sibling hashes from leaf to root. The requester supplies the claimed pool ID and amount.

Reuse the stake tree within the epoch. On a rollback restore the tree at the common ancestor before following the competing branch. Two forks can have different weights for the same epoch. A cache indexed solely by epoch would be unsafe.
