# Sustained demand on the v2 private network

The CIP calls for sustained transaction traffic and script execution with mainnet-scale UTxO counts. The [earlier private pair](combined.md) replayed a sample of 1,024 demand rows using one script and a single chain of change outputs. This experiment preserves the order of a busy mainnet interval, consumes a different funded input in every transaction and compares adopted blocks to scheduled demand. The reference node, header format and activation rules are unchanged.

## Choosing the interval

The [unmodified replay](replay-evidence.md#independent-control-from-the-unmodified-checkpoint) supplies six integers per block across 30 mainnet epochs. The [driver](../readiness/sustained.py) verifies the SHA-256 of the uncompressed series. It partitions it from offset zero into 155 complete, nonoverlapping windows of 4,096 blocks. For each window it divides each per-block mean by its counterpart over all 638,103 blocks, including the incomplete tail. It maximizes the smallest of the four ratios below and resolves ties by taking the earliest window. The result is a stress case. It cannot estimate the frequency of congestion.

| Quantity | Full 30 epochs | Selected 4,096 blocks |
| --- | ---: | ---: |
| Block bytes | 5,637,384,934 | 81,470,353 |
| Transactions | 5,570,192 | 56,560 |
| Ledger transaction bytes | 5,093,139,576 | 77,973,851 |
| Declared execution steps | 601,094,529,623,419 | 13,814,211,779,904 |

The window starts at zero-based offset 90,112 and runs from slot 192,940,973 through 193,025,577. It includes 518 empty blocks. The median, p95 and p99 transaction counts are 5, 54 and 68 by nearest rank. The first 2,560 rows contain just 9,797 transfers. Most of the demand is concentrated near the end.

## What gets executed

* One demand row follows each producer adoption. Private slots are accelerated. The original slot gaps, transactions, smart contracts and distribution of individual transaction sizes are outside this experiment. The driver uses the original transaction count per row and pads each synthetic transaction toward that row's mean transaction width. Minimum transfer size and the metadata cap affect actual bytes.
* A second signing key spends a different 2 ADA enterprise output in each transfer. These 56,560 outputs replace the same number of dormant genesis outputs. The primary input links the transactions in order. A nonempty batch deposits 100 ADA at a delegated address. A fixed collateral output supports the script spends. The full-size genesis contains 10,734,520 outputs and 2,875 pools. Most of those outputs remain untouched.
* Cumulative declared steps determine the number of invocations, rounded to the nearest 650 million steps with any shortage carried forward. Each spend requests 1.5 million memory units. There are 10,627 [integer sums](../readiness/variable_sum.uplc) with 33 possible upper bounds and 10,626 [hash chains](../readiness/hash_chain.uplc) with distinct preimages. The total request is 13,814,450,000,000 steps. These are declared budgets. Measuring actual machine costs requires separate instrumentation. Both programs use Plutus V2. Neither represents the full diversity of mainnet validators.
* The producer rejects an incorrect sum first. The relay stops during the burst at or after height 2,600. Restart waits for an epoch boundary and at least 96 further producer blocks. The [audit](../readiness/v2_sustained.py) requires traffic while offline and after the socket reopens. It checks matching chains, every script witness, budget, datum, input, signature and change amount, plus stake promotion and the existing independent v2 commitment and proof checks. The node validates KES and Praos. The Python transaction signature check covers the two payment keys.
* Lag counts producer blocks from demand row to inclusion. The earliest possible value is one. Backlog compares cumulative demand through row i with cumulative inclusions through height i+1. It includes any queue in the submission driver. Extra drain blocks count against observed throughput. The driver fails if a second window elapses without including all demand.

## A cutoff can conceal unfinished work

The first pilot used stock Linux 11.2.4, 150,000 initial outputs, 3 ms slots and a relay restart at the first boundary. A short preflight accepted 492 transfers and rejected the wrong sum. Under the full schedule the pilot submitted transactions serially in the same loop that observed block events. At the old cutoff both nodes agreed on all 4,105 blocks through slot 135,661. Those blocks held 44,870 of the 56,560 scheduled transactions. The backlog peaked at 12,557 and stood at 11,937 when the last row was due for inclusion. Eight more blocks reduced that to 11,690. The relay had reached height 4,661 by the final check. **The measured prefix failed the coverage requirement.** This result alone cannot attribute the delay to the ledger, the driver or network capacity.

The [cutoff trace](../results/qualification/sustained-cutoff.bin) records slot, serialized block bytes and transaction count as three big-endian unsigned 32-bit integers per block. The regression test recomputes the backlog from the historical schedule. The revised driver prepares signatures before startup, observes epochs independently of the single submission queue and waits for complete inclusion. The restart also moved into the high-demand interval. Several things changed, so differences between runs cannot be attributed to one intervention.

## Reproduction

Use the repository requirements and the pinned 11.2.4 Linux executables. Run the first two commands for the short offline checks. Aiken v1.1.21 regenerates the script bytes. For the pilot use a fresh output directory. The full-size workflow uses the same candidate tool identities as the combined test and rechecks its uploaded archive against the original suite.

```sh
python3 -m unittest discover -s readiness -p test_qualification.py -k Sustained -v
PYTHONPATH=readiness python3 -c 'import sustained; print(sustained.reference())'
aiken uplc encode --cbor --hex readiness/variable_sum.uplc
aiken uplc encode --cbor --hex readiness/hash_chain.uplc
python3 readiness/v2_sustained.py pilot --stock --pilot --run "$NODE" "$CLI"
python3 readiness/v2_sustained.py pilot --stock --pilot
gh workflow run candidate.yml --ref main -f sustained=true
```

The workflow uses two processes on one Ubuntu runner and delayed loopback TCP. Production qualification and the public activation rehearsal remain open. A private restart also leaves fork competition, rollback and signed invalid commitments under this exact workload to be tested.

## Reduced stock run with complete inclusion

The second pilot began the relay outage at the burst. Its original report reader still expected the first boundary. It rejected the later outage after the nodes had shut down. The reader at [9e67bab](https://github.com/jtranq/cardano-consensus-commitments/tree/9e67babf5b9e405eb0b87858cada2ab1065d1822) reprocessed the same network archive with the specified outage height and the first subsequent boundary. Both nodes agreed on the 4,759 blocks through slot 159,327 over 12 private epochs. During the 311 blocks from the producer's stop observation through the restart request, the producer included 7,611 transfers. The socket reopened at producer height 3,008. Another 36,105 transfers were included after reopening.

At height 4,104 the chain included 44,750 transactions. Only 44,754 submissions had returned. The serial submission path, including the wait for node responses, accounts for almost the entire outstanding count at that point. The observation cannot separate client CPU, submission protocol, admission checks and node backpressure. The run needed 654 more blocks for full inclusion. No production overhead estimate follows from this run. The local machine was shared with other checks.

## Full-size producer and relay

The [candidate job](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53262583309/job/164944743375) on 2 January 2027 used the [combined private tools](combined.md), including node SHA-256 `63f72fd8d985b9715e25df1820f61bef9cbd94af2bb9b97d5e4dda6eee71ccfd`. It passed the activation rehearsal before starting the workload. Both processes began with 10,734,520 outputs. The validator matched the producer byte for byte through the measured cutoff. After downloading the network archive the workflow regenerated the genesis, rechecked the chains and obtained the same summary SHA-256 `27769bc4544186c55e3133e07422ea1e89f525338385b89765898dd531a2b76c`.

| Observation | [Stock 11.2.4](../results/qualification/sustained/stock.json) | [Signed v2](../results/qualification/sustained/candidate.json) |
| --- | ---: | ---: |
| Measured blocks | 4,105 | 4,105 |
| Epochs represented | 12 | 13 |
| Last private slot at 10 ms | 159,838 | 169,064 |
| Transactions and separate genesis inputs spent | 56,560 | 56,560 |
| Plutus V2 spends | 21,253 | 21,253 |
| Serialized block bytes | 81,227,377 | 81,368,014 |
| p99 transactions per block | 70 | 70 |
| Peak scheduled transactions awaiting inclusion | 1,809 | 1,078 |
| Lag in blocks, median / p95 / p99 | 7 / 36 / 77 | 2 / 9 / 49 |
| Transactions during confirmed relay outage | 7,525 | 15,381 |
| Transactions after socket reopening | 15,246 | 11,927 |
| One-time slow submission retries | 6 | 5 |
| Producer peak RSS in KiB | 6,034,404 | 6,092,296 |
| Initial / restarted relay peak RSS in KiB | 6,050,104 / 6,315,932 | 6,104,616 / 6,372,180 |
| Bytes across the delayed link | 85,673,334 | 85,988,836 |

The v2 producer confirmed the outage at height 2,670, requested a restart at 3,127 and observed the socket again at 3,603. The relay reached height 4,194. Verification stops at height 4,104. At the first block in each of 13 epochs the two proof implementations agreed on 74,750 pool openings and rejected 523,250 mutations. The signed commitment and the 34-byte encoding increase were checked on each block. The observed p99 execution budget of 19.5 billion steps is close to the historical 19.874 billion. There were 823 empty candidate blocks versus 518 in the source window. Some batches split or combined. The two runs used different hosts, fresh keys, different slot schedules and different block packing. Neither RSS differences nor inclusion lag estimate the cost of the extension. Inclusion lag includes queuing and is distinct from the [forging and validation latency limits](statistics.md).

The [fault exercise](burst.md) tests a higher concentration of script activity. The full-length run establishes private recovery on one host. It does not establish public deployment, independent operators, chain settlement, a sustained service level or performance qualification.

## Inspect the evidence

The [receipts](../results/qualification/sustained/evidence.json) include epoch samples of completed submissions, corresponding counts observed in adopted blocks and hashes of all three summaries. At each sample, the amount of scheduled traffic is fixed by height. The driver records the number of successful submissions after the snapshot query, so a sample can include a response that arrived while the query was in progress.

Each retained `*.bin.zst` contains six unsigned 64-bit big-endian integers per adopted block. They are slot, slot gap from the previous block or origin, encoded block bytes, transaction count, block body bytes and declared steps. The fifth field differs from the stock mainnet ledger series, where it counts transaction bytes. The compact series permit checks of every aggregate, lag, epoch and backlog count. They omit signatures and proof material. The full signed archive is necessary to recompute the commitments.

```sh
python3 readiness/sustained_evidence.py
python3 readiness/sustained_evidence.py --restore
```

The second command uses GitHub CLI with Actions read access. It verifies the original private suite and the `v2-sustained` upload by artifact ID and SHA-256 and rechecks both downloaded chains. Archive retention was requested for 14 days. The compressed block series and summaries stay in this repository after expiration. To generate new evidence run the workflow in [Reproduction](#reproduction). New genesis keys and slot schedules produce different hashes.

A [separate runner](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53269919637/job/164967884093) retrieved and verified both original archives. The [snapshot study](snapshot-pressure.md) examines slow submissions on stock and includes a longer 8,192-row recovery exercise.

### Preserve the original archives

Use a new directory for each pair. The first command downloads both ZIPs through GitHub CLI and rechecks the run. The second uses only the local files and repository inputs. It needs no GitHub credentials. The reader checks file count, size and SHA-256 before extraction, then rebuilds the observations from the private suite and signed chain. Extra files and recompressed ZIPs fail the check. Keep the matching repository revision with the archives.

```sh
python3 readiness/sustained_evidence.py --save-zips sustained-zips
python3 readiness/sustained_evidence.py --zips sustained-zips
```

Use the corresponding workload selector on both commands for any other published run. A local copy preserves the original evidence after GitHub expires the artifacts. It does not authenticate the chain outside the private fixture or prove independent operation.
