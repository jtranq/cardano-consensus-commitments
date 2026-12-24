# Preparing the next epoch's stake commitment

An epoch can start with two competing blocks. Each producer needs the active stake root before signing its own header. Building the tree at that instant puts all the work on the first forge. The [three-host pilot](WAN.md) found slow first forges and could not separate cache misses from other work.

## Implementation

The [ledger library](https://github.com/jtranq/cardano-ledger/commit/241b6e53af5721e3bc0934fc19e558c5ea8ba688) hashes ordered pools using a running count, the previous key, a checked stake sum and at most one digest per subtree size. Adjacent completed subtrees merge left to right. At the end the smallest outstanding subtrees merge first to preserve the existing rule for odd counts. This computes the same BLAKE2b-256 root without retaining proof paths. A proof server can still use the original tree builder.

In [Conway's epoch rule](https://github.com/jtranq/cardano-ledger/blob/4d36cc26f1bd9542db73623119b2f80476ee0d35/eras/conway/impl/src/Cardano/Ledger/Conway/Rules/NewEpoch.hs#L174-L188), the outgoing state's `ssStakeMarkPoolDistr` becomes the next active `nesPd`. The [consensus fork](https://github.com/jtranq/ouroboros-consensus/commit/190331c15fd401472fcbb68a40034fde99bc68dd) consumes up to 16 entries from that ordered map per applied block after the current commitment has passed validation. This spreads 2,875 pools over 180 blocks. The batch size is an implementation choice. Neither it nor the progress changes the header bytes or the validity rule.

Each ledger version holds its own active root and progress. A rollback restores both with the parent. A tick can promote a completed digest only for the immediate successor of its source epoch. If work is incomplete, the epoch jumps, or the node reloads a snapshot, the next check uses the active distribution directly. Preparation never trusts a peer's digest. The cache stays out of the snapshot and requires no new database.

## Diagnostic design

Keep the [original acceptance criteria](READINESS.md) unchanged. Synchronization must increase by less than 1%, forging and validation p99 by less than 1 ms each and memory by less than 2%. No extra persistent database is allowed. A deployment assessment still requires at least 30 consecutive mainnet epochs and representative multi-node tests with realistic network conditions, state and script execution.

Build one diagnostic executable. Run the same 8,919 synthetic payments and epoch 640 pool weights on a local producer and two relays with independent simulated paths. Use the [original local workload](READINESS.md#private-network-design) and fresh databases. Run the following configurations in order and then reverse the order. Use the same keys and transaction bytes across modes. The network magic selects the rule. A signed header cannot select a weaker check.

| Mode | Private magic | Signed field |
| --- | ---: | --- |
| Baseline | 20261225 | Absent |
| Transactions | 20261226 | Transaction root and 32 zero bytes |
| Stake | 20261227 | 32 zero bytes and active stake root |
| Combined | 20261224 | Both roots as in the original private network |

The last three modes combine the two inputs into one context-bound digest. They each add 34 bytes. The single-subtree modes exist only to measure cost. Measure the transaction computation, active stake cache hits and misses, preparation batches and combination separately. Record the ledger transition to the outer result constructor, the existing end-to-end trace intervals, garbage collection intervals, total heap allocation, RSS and database layout. Timing markers add work. These runs help attribute costs and cannot establish acceptance.

## Reproduction

Use the [build prerequisites](WAN.md#reproduction) with Python 3.11 or newer. Each build uses a fresh directory. The trace build enables GHC event markers. The plain build compiles them out.

```sh
plain="$PWD/.work/plain"
trace="$PWD/.work/trace"
cli="$(command -v cardano-cli)"
lab=$(mktemp -d /tmp/cc-phase-XXXXXXXX)
out="$PWD/.work/diagnostics/isolation"
mkdir -p "$(dirname "$out")"
cp results/readiness/0-on.csv "$(dirname "$out")"
bash devnet/build.sh "$plain" precompute
bash devnet/build.sh "$trace" trace
python3 readiness/testnet.py "$trace/honest" "$cli" results/readiness "$out" \
  --isolate --trace --rounds 2 --work "$lab/network"
python3 readiness/audit_network.py "$lab/network" "$out" --isolate --rounds 2
python3 readiness/partial_epoch.py "$trace/honest" "$cli" results/readiness "$out/partial.json"
python3 devnet/scenarios.py "$plain/honest" "$cli" "$(command -v cardano-node)" "$plain/incompatible" "$out"
python3 readiness/divergence.py "$plain/honest" "$cli" "$out"
```

Use the active pool rows from the [historical replay](READINESS.md#reproduce-the-replay) in `$data/measure/0-on.pools`. Build the benchmark against the same pinned library. Each sample evaluates a cold digest from decoded pool rows. Alternate the order of the two implementations over ten rounds. Check both against Python and the published per-epoch roots.

```sh
(cd "$trace" && cabal build exe:commitment-pair)
bench=$(cd "$trace" && cabal list-bin exe:commitment-pair)
python3 readiness/pool_cost.py "$bench" "$data/measure/0-on.pools" results/readiness/0-on.csv "$out/pools.csv"
python3 readiness/isolation_report.py "$out" --write
python3 readiness/isolation_report.py "$out"
```
