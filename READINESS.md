# Testing the cost of transaction and stake commitments

A node that validates every block needs to reconstruct the commitment even if nobody asks it for a proof. We propose four performance requirements for the two-subtree [header experiment](DEVNET.md). Synchronization should take less than 1% longer. The increase in p99 latency should stay below 1 ms for both forging and validation. Peak memory should rise by less than 2%. Validation should need no additional persistent database.

**The proposal has not established mainnet readiness.** The private network changes the signed Praos header and the block validity rule. The historical mainnet experiment leaves headers and ledger rules unchanged. A deployment would require a protocol upgrade. These experiments exclude the UTxO commitment and historical proof serving.

The [three-host pilot](WAN.md) measured live forging, validation and synchronization with the optimized signed-header build. It missed the proposed bounds. Median synchronization time rose 3.48% and 3.91% across two pairs. The earlier single-host network results below use a different workload.

The [local follow-up](ISOLATION.md) precomputed stake roots on the current branch and separated the transaction and stake costs. It also checked cold fallback, invalid commitments and recovery from stake-changing forks. The [Linux repeat](LINUX.md) used the same four modes with swap disabled. Both plain-build pairs exceeded the validation and memory limits. The original limits still apply.

The [fixed schedule trials](SCHEDULE.md) use repeated baselines and identical block bodies. The compact representation reduced live memory at the final checkpoint. Validation and synchronization still need work.

A [longer synchronization trial](LONG-SYNC.md) increased the workload to 8,194 signed blocks. Median paired changes were +1.63% and +0.62% on the two links. Repeated baselines still varied by enough to change the conclusion on both links.

In the [Linux repeat with CPU affinity](SYNC-LINUX.md) the primary median stayed below 1% on both simulated links. Four of twelve individual comparisons exceeded 1%. Four peak memory comparisons exceeded 2%. The original thresholds still apply.

The [longer three-host trial](WAN-LONG.md) measured median synchronization changes of −0.03% in the UK and +5.76% in Japan. The independent verifier reproduced all 4,414 live commitments. Forging stayed within the limit in the completed planned pair. Validation and observer memory exceeded their limits. The second control ended on competing tips.

The [validation follow-up](VALIDATION.md) found that the UK relay's p99 gap persisted on apparent chain extensions away from the reward deadline. In four local six-node trials the independent checker reproduced all 1,753 commitments. The cause of the distributed delay remains unresolved.

In [36 Linux replays with fixed arrivals](FORK-REPLAY.md) all 4,680 branch switches selected the expected tip. With fewer timing markers the validation thread allocated 3.27% more. Two of six pairs still exceeded the 1 ms p99 limit from the first ledger push.

## Mainnet results

The [optimized Linux replay](PILOT.md) repeated this workload twice in opposite orders. Both pairs met the three offline targets on that host. Elapsed time increased by 0.20% and 0.45%. Validation p99 increased by 0.159 ms and 0.157 ms. Peak RSS changed by +0.76% and −4.25%. There was no swap activity. The earlier Mac run below used a different root implementation and remains part of the evidence.

### First comparison on the Mac

**The first pair failed the proposed performance criteria.** The two implementations agreed on every transaction, stake and combined root across all 638,103 blocks. The two Haskell runs also produced byte-identical stake inputs. The independent balance checks covered 80,486 positive pool entries. The ledger included another 4,506 zero balances.

| Measurement | Control | Enabled | Observed change |
| --- | ---: | ---: | ---: |
| Offline full replay | 7,241.27 s | 12,879.09 s | +77.86% |
| Validation p99 | 61.454 ms | 108.652 ms | +47.198 ms |
| Process peak footprint | 23.237 GB | 23.791 GB | +2.38% |
| Peak resident set | 7.381 GB | 7.258 GB | −1.66% |
| Cumulative heap allocation | 7.432 TB | 7.453 TB | +0.29% |
| Page faults | 2,046 | 19,636 | 9.6 times as many |

The [paired measurements](results/readiness/summary.json) used one Apple M5 with 16 GB RAM. We ran the enabled process first. Both peak footprints exceeded physical memory and swap use varied. The observed wall time difference was 5,638 seconds. The directly timed computation occupied only 53.91 seconds, or 0.42% of the enabled loop. That interval excludes indirect costs such as extra garbage collection. One sequential pair under different memory pressure cannot establish how much of the difference the implementation caused. A repeat on an otherwise idle host with enough memory for both runs and reversed execution order is necessary.

The direct computation took 51 µs at the median and 550 µs at p99. The slowest sample took 149.83 ms. The first block of each epoch rebuilt the stake tree and reached 62.51 ms. In epoch 660 the direct p99 reached 3.111 ms. These costs can be obscured by a pooled percentile. The [enabled](results/readiness/0-on.csv) and [control](results/readiness/0-off.csv) records retain each epoch separately.

## What the mainnet replay measures

The [instrumented analyser](https://github.com/jtranq/ouroboros-consensus/commit/a43139976e67d25f3bfd546e3a8c8a13abc79b33) starts from the final block of epoch 639 at slot `191116786`. It fully validates headers and applies blocks through the end of epoch 669 at slot `204076791`. No later snapshot is injected. The input includes 638,103 consecutive blocks and 5,570,192 transactions. Epoch 660 alone has 1,780,896 transactions.

The control and enabled processes use the same executable. Both emit ledger timings, the active pool balances at each boundary and fixed-width samples for every block. The control writes zeros in place of the three hashes. The enabled process builds the stake tree on the first block of each epoch and hashes ordered transaction IDs on every block. The replay clock includes trace output and garbage collection. It excludes loading the initial snapshot. Whole-process time includes startup and shutdown.

The validation measurement adds the time to compute the commitments to the time to validate each block before taking the nearest-rank 99th percentile. Historical headers contain no new field. This measures the cost of the computation during local ledger replay. It omits block download and the cost of checking an extended header. We report live node measurements separately. A difference between two p99s does not bound the worst individual block.

The [Python decoder](readiness/archive.py) checks the index, block CRCs, header hashes, parent links, heights and body hashes. It hashes original CBOR transaction bodies and builds the transaction trie independently of Haskell. It checks the epoch counts against [Koios](https://api.koios.rest/api/v1/epoch_info?_epoch_no=640). The [report](readiness/readiness_report.py) requires both processes to agree on all stake inputs. It compares the first active distribution to the mark snapshot decoded directly from the epoch 639 checkpoint. It compares every positive pool balance to the [public distribution for two epochs earlier](https://aggregator.release-mainnet.api.mithril.network/aggregator/artifact/cardano-stake-distribution/epoch/638). That archive omits zero balances. The stake tree includes them. After the initial checkpoint the Python stake calculation uses rows exported by the ledger. This independently tests the commitment algorithm, with one implementation of the full ledger transition.

The [input hashes](readiness/inputs.sha256) identify the [Amaru checkpoint](https://pub-b844360df4774bb092a2bb2043b888e5.r2.dev/mainnet/index.json), mainnet configuration and immutable archives. Historical public files supply benchmark inputs and cross-checks. The on-chain rule has no dependency on Koios, Amaru or Mithril. Pinning a downloaded file identifies the experiment and does not authenticate a checkpoint for a light client.

## Reproduce the replay

Use the Haskell prerequisites in [the build instructions](REPRODUCE.md), GHC 9.6.7 and Python 3.11. Use a fresh data directory with room for the compressed archives, expanded database and temporary files. Allow ample RAM for the in-memory ledger. The two full runs take hours on a laptop.

```sh
python3 -m pip install cbor2==5.6.5 zstandard==0.25.0 bech32==1.2.0 cryptography==44.0.2
python3 -m unittest discover -s scripts
python3 -m unittest discover -s devnet
python3 -m unittest discover -s readiness
build="$PWD/.work/readiness-build"
data="$PWD/.work/mainnet"
out="$PWD/.work/results"
bash scripts/build.sh "$build" readiness
python3 readiness/fixtures.py "$data"
python3 readiness/archive.py "$data" --keep-from 8844
python3 readiness/replay_mainnet.py "$build/db-analyser" "$data" "$data/measure"
python3 readiness/readiness_report.py "$data" "$data/measure" "$out"
python3 readiness/traffic.py "$data" "$data/measure/0-on.pools" "$out"
```

For a quick check use `--smoke` with a separate output directory. This checks 128 blocks per process and cannot produce a full report. To reverse the execution order in a second pair pass `--rounds 2` to both replay and report commands. Each epoch's `sequenceSha256` covers the ordered concatenation of its 8-byte big-endian slots and 32-byte combined roots.

## Computing the root without building proofs

For validation the node needs only the root. A [second Haskell routine](https://github.com/jtranq/cardano-ledger/commit/a8b7fab0d7562ef4df1800e7222a1d5aa86bd1ee) hashes ordered children directly. It shares the first 512 encoded indices across blocks. Longer lists use the same encoding without growing the shared table. The existing proof builder still supplies inclusion paths.

Four passes over the same decoded transaction IDs and active distributions reproduced every combined root in both modes. The median total time in the block loops fell from **6.515 s to 4.657 s** across 638,103 blocks. Cumulative allocation fell from 20.11 GB to 10.77 GB. In epoch 660 the median of the four p99 measurements fell from 397 µs to 228.5 µs. See [the per-epoch measurements](results/readiness/root-cost.csv).

This isolated test starts a fresh process per epoch and mode. It alternates order and excludes decoding, the initial stake build, ledger validation and sample output. The loops use precomputed IDs. These savings cannot be subtracted directly from the full replay. A preliminary run was interrupted by host sleep and was repeated in full. The live node and paired replay use the original routine.

After the full report above, run the following commands to repeat the comparison. The driver checks each epoch against the previously verified sequence digest.

```sh
roots="$PWD/.work/root-build"
bash scripts/build.sh "$roots" root-only
python3 readiness/root_cost.py "$roots/commitment-pair" "$data" "$data/measure/0-on.pools" "$out"
```

## Private network results

One producer and two relays ran on the same 16 GB Apple M5. We ran control then enabled and reversed the order in the second pair. Each process used two GHC capabilities and a 512 MiB heap limit. Each trial included 8,919 signed transfers in 1,026 measured blocks. Every node stored the [same measured chain](results/readiness/network/chains.json) as its two peers. Python reproduced all 2,052 signed commitments. All 2,052 control headers omitted the extra field.

| Live measurement | Control | Enabled | Observed change |
| --- | ---: | ---: | ---: |
| Forging p99 | 0.843 ms | 1.368 ms | +0.525 ms |
| Producer validation p99 | 22.339 ms | 22.336 ms | −0.003 ms |
| 90.84 ms link validation p99 | 29.146 ms | 27.791 ms | −1.355 ms |
| 209.39 ms link validation p99 | 32.111 ms | 32.924 ms | +0.813 ms |
| Producer peak RSS | 419.00 MB | 418.04 MB | −0.23% |
| 90.84 ms link peak RSS | 429.38 MB | 432.62 MB | +0.76% |
| 209.39 ms link peak RSS | 426.18 MB | 436.73 MB | +2.48% |

All 12,312 validation intervals were observed. Pooling both pairs hides a miss on the longer link. The p99 validation difference was +0.920 ms in the first pair and +1.080 ms in the second. Peak RSS on that relay rose 7.75% and 2.25% respectively. See the [per-trial and pooled results](results/readiness/network/network.json) and [block-level timings](results/readiness/network). The slowest enabled forge took 10.769 ms. These samples cannot establish a stable sub-millisecond effect.

The two modes carried about 8.46 MB of body data per trial against a target of 8.48 MB. Transactions per block at p99 were 115 in control and 114 with commitments. The maximum was 334 in control and 331 with commitments. Leadership, packing and the exact boundary slots varied. The machine changed power source during the trials. These four runs cannot substitute for repeated measurements on independently hosted nodes under a representative mix of script and payment traffic.

## Synchronization and storage

Sixteen [fresh-peer syncs](results/readiness/network/catchup.json) recovered the expected tip and stake. Each link had four observations per mode. Median time on the 90.84 ms link rose from 4.3974 s to 4.3985 s (+0.03%). On the 209.39 ms link it rose from 9.1332 s to 9.1460 s (+0.14%). Peak peer RSS on the longer link rose from 404.19 MB to 425.21 MB (+5.20%). One enabled chain included a trailing block beyond the measured window. These small samples cover about 1,026 blocks each. **They do not establish less than 1% additional mainnet synchronization time.**

The [database audit](results/readiness/network/database.json) found the same file groups in both modes. The [transition encoder](https://github.com/jtranq/ouroboros-consensus/blob/b534566f5cb636fba9852e0e12ad8f34114e3585/ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Ledger/Ledger.hs#L852-L861) omits the cached root. A node needs no new persistent database for validation. Each extended header is 34 bytes longer than the encoding of that same header without the field. That is 69,768 bytes across the measured enabled blocks. At the same encoding the historical 30-epoch window would have added 21.70 MB of raw header data before duplication, indexes and transport.

After shutdown the enabled databases occupied 22.22 to 22.26 MB per node versus 21.95 to 21.96 MB in control. All retained enabled snapshots came from epoch 1 and all controls from epoch 0. The snapshot size difference alone was about 0.22 MB per node. These directory totals do not isolate the cost per block.

## Private network design

The [workload](results/readiness/traffic.csv) samples 1,024 mainnet blocks stratified by transaction count. A producer accepts 8,919 signed transfers over a local submission connection. Their metadata approximates the sampled block sizes. The first transfer of each nonempty batch moves 100 ADA from an enterprise address to delegated stake. The test checks their exact order on disk and the change in active stake two epochs later. The block producer decides packing. The transfers do not simulate Plutus execution or the full mainnet UTxO set.

The [genesis weights](results/readiness/weights.json) assign every epoch 640 pool balance to a disposable test identity. Only the largest pool signs blocks. Each 14,000-slot epoch uses 10 ms slots with a security parameter of 700 and an active slot coefficient of 0.99. This compresses time to exercise multiple stake rotations. All three processes share one machine. Two separate relays fetch from the producer over bidirectional TCP proxies. The configured RTTs of 90.84 and 209.39 ms approximate US to Europe and US to Asia Pacific delays using [published regional measurements](https://leios.cardano-scaling.org/benchmarks/leios-40k260k-200B-2026-10-22.html). Each direction has its own ordered queue and a 100 Mbit/s serialization rate. This models latency and bandwidth without independent hosts, packet loss or competing network traffic.

Forging starts at the mempool snapshot trace and ends at the forged block trace. The validation interval runs from the start of the ledger database push to the valid candidate event for the same hash. Batches can omit an intermediate valid candidate event. The report counts unmatched observations and never imputes a zero. Relay latency from forging includes network transport. Peak RSS comes from each child process. The pooled comparison uses the highest observed RSS per role. Database sizes include regular files after shutdown. A separate cold sync test times the first connection data to acceptance of the frozen tip. It requires the same tip and active stake after rebuilding from block files alone and after syncing a new peer without a ledger snapshot.

## Rejection and recovery

The [negative tests](results/readiness/network/scenarios.json) used one stock producer that omitted the root and a second producer that signed a root for the wrong network. The validator rejected both first blocks with `InvalidCommitment` and adopted neither. A separate relay restarted at height 35, recovered from its ledger snapshot and caught up to height 47. The first two-producer scenario rolled back 13 blocks across the boundary at slot 800.

For the [different-stake tests](results/readiness/network/divergence.json), a 100 ADA payment appeared only on the branch that would lose. The producers remained disconnected for two epoch boundaries so the difference entered active stake. A checker reconstructed both signed chains using the stake snapshots from their respective nodes. The three runs used fresh keys and rolled back 63, 54 and 66 blocks. Each losing node reported the winning tip and stake root after switching. All three recovered both values again after restarting without peers.

Two preliminary setups failed to exercise this switch. With 1.2% and 1.8% of stake online, ChainSync reported `CandidateTooSparse`. The candidate needed to overtake the incumbent before the [forecast horizon](https://github.com/jtranq/ouroboros-consensus/blob/b534566f5cb636fba9852e0e12ad8f34114e3585/ouroboros-consensus/src/ouroboros-consensus/Ouroboros/Consensus/MiniProtocol/ChainSync/Client.hs#L1822-L1858). At 0.6% and 10%, the losing producer logged `TraceNoLedgerView` after a 721-slot gap. The final configuration used 2% and 22.5% with the rest offline. It kept the losing branch within the 120-block rollback limit. These are deliberately constructed recovery tests. They do not establish how often a deep fork would occur on mainnet.

## Deployment assessment

The current evidence supports further testing. It does not establish the proposed performance bounds. The [Linux pilot](PILOT.md) covers two pairs on one host. Repeat the optimized replay on independently allocated hosts and representative operator hardware. Repeat the three-host comparison over longer chains and match retained snapshot epochs across modes. Include mainnet-scale ledger state and script execution. Continue measuring first blocks separately and record whether the next root was ready.

## Reproduce the private network

Build the test binaries and obtain the matching stock node and CLI as described in [the private network instructions](DEVNET.md). The checked-in demand and weights allow running this test independently of the mainnet replay. Use a short private path for node sockets and generated keys. Keep the work directory out of source control.

```sh
nodebuild="$PWD/.work/header-test"
cli="$(command -v cardano-cli)"
lab=$(mktemp -d /tmp/cc-lab-XXXXXXXX)
net="$PWD/.work/network-results"
bash devnet/build.sh "$nodebuild"
python3 readiness/testnet.py "$nodebuild/honest" "$cli" results/readiness "$net" --work "$lab/trials"
python3 readiness/audit_network.py "$lab/trials" "$net"
python3 readiness/catchup.py "$nodebuild/honest" "$cli" "$lab/trials" "$net"
python3 readiness/network_report.py "$net"
python3 devnet/scenarios.py "$nodebuild/honest" "$cli" "$(command -v cardano-node)" "$nodebuild/incompatible" "$net"
python3 readiness/divergence.py "$nodebuild/honest" "$cli" "$net"
```
