# Snapshot frequency and restart coverage

The original [full-size private workload](sustained.md#full-size-producer-and-relay) recorded five slow submissions on the v2 producer and six on stock. The two runs used different hosts. To investigate the stock behavior we kept the Linux 11.2.4 node and CLI, 6,000 MiB per-process heap cap, 10,734,520 initial outputs, 2,875 pools, 10 ms slots, 14,000-slot epochs, local delayed link and traffic generator. We changed just the snapshot interval setting on both nodes. Each trial generated fresh keys and its own leader schedule. Other local checks shared the machine.

## Why try a longer interval

The [private genesis helper](../devnet/cluster.py) sets `SnapshotInterval=40` and `RateLimit=1`. In the pinned [Ouroboros Consensus policy](https://github.com/IntersectMBO/ouroboros-consensus/blob/88ae3dbc203891130b77247d9efd0f5606da1533/ouroboros-consensus/src/ouroboros-consensus/Ouroboros/Consensus/Storage/LedgerDB/Snapshots.hs#L636-L649), an explicit interval is a number of slots. The default interval constructor resolves to 40 times the security parameter. The [sanity check](https://github.com/IntersectMBO/ouroboros-consensus/blob/88ae3dbc203891130b77247d9efd0f5606da1533/ouroboros-consensus/src/ouroboros-consensus/Ouroboros/Consensus/Storage/LedgerDB/Snapshots.hs#L773-L789) warns when the rate limit or maximum delay reaches the interval. Forty compressed slots take 0.4 seconds, below the one-second rate limit. The stock node logged `RateLimitExceedsInterval`.

The comparison used one private epoch per interval, 140 seconds, keeping two snapshots, no scheduled write delay and a one-second rate limit. This is an experimental setting. Real network timing, the delay policy, storage and restore requirements must guide an operator's choice.

## Same 4,096 demand rows

| Measure through height 4,104 | [40 slots](../results/qualification/sustained/stock.json) | [14,000 slots](../results/qualification/sustained/sensitivity.json) |
| --- | ---: | ---: |
| Private epochs represented | 12 | 9 |
| Seconds between first and last observed adoptions | 1,598.207 | 1,161.172 |
| Completed snapshot writes | 37 | 6 |
| Sum of completed write durations, seconds | 1,269.429 | 210.919 |
| Median completed write duration, seconds | 34.950 | 28.534 |
| Maximum completed write duration, seconds | 45.131 | 71.404 |
| Gaps of at least 500 slots between adopted blocks | 63 | 11 |
| Explicit slow submission retries | 6 | 0 |
| Peak scheduled transactions awaiting inclusion | 1,809 | 1,981 |
| p99 lag in producer blocks | 77 | 55 |
| Outstanding transactions after all demand rows | 0 | 168 |
| Outstanding transactions eight blocks later | 0 | 0 |
| Producer height when the relay socket reopened | 3,538 | 4,699 |

The [original write events](../results/qualification/sustained/stock-snapshots.json) and [second trial](../results/qualification/sustained/sensitivity-snapshots.json) each include one write in progress at the cutoff. The sums omit it. Writes can overlap other work. Their durations cannot be added to block latency or treated as exclusive CPU time. Slot gaps also reflect leader availability. A single trial per setting gives no causal estimate, confidence bound or hardware qualification.

**The 14,000-slot trial missed the recovery requirement.** The producer measured 22,767 transactions while the peer was confirmed offline. It requested restart at height 3,323. The producer finished the measured prefix before the relay socket reopened. The peer subsequently reached height 4,146 and matched all 4,105 retained blocks. There was no evidence of a script spend after reopening in that prefix. The first summary attempt failed on an empty percentile sample. The diagnostic reader now records the missing sample explicitly and rechecks the retained network. The standard workload checker still requires traffic after reopening.

The zero retries justify a controlled snapshot study. They do not establish that snapshotting caused the original slow submissions. The larger maximum write time and backlog are also relevant. Freeze snapshot settings, CPU and disk policy, seed schedule, admission workload and a post-restart traffic target before collecting paired production data. The stock warning and retries supply no evidence for changing the CIP's 34-byte header extension.

## Longer restart observation

A follow-up kept the 14,000-slot interval and doubled the demand trace to 8,192 rows. Applying the [same selection rule](sustained.md#choosing-the-interval) to complete 8,192-row windows selected the same starting offset of 90,112. The new checker requires exact equality of the first 4,096 rows with the shorter window. The extended sample ends at mainnet slot 193,110,812. It has 101,369 transactions, 133,628,946 transaction bytes and 21,400,943,704,212 declared steps. Rounding produces 32,925 private script spends requesting 21,401,250,000,000 steps.

The [extended stock pair](../results/qualification/sustained/extended.json) matched 8,201 blocks through private slot 167,710 across 12 epochs. The producer recorded 17,134 transactions while the relay was confirmed offline. The socket reopened at producer height 4,324. Demand continued for 41,312 transactions including 10,731 script spends. The relay reached height 8,205. The peak backlog was 671, p99 inclusion lag was eight producer blocks and the backlog cleared before the eight extra observation blocks.

The [producer log extract](../results/qualification/sustained/extended-snapshots.json) records 11 completed writes totaling 462.674 seconds over 1,676.855 seconds between observed endpoints, with 19 slot gaps of at least five seconds. One submission received a `MempoolTxTooSlow` rejection after 14.841 seconds and succeeded on the one allowed retry. The longer interval eliminated the configuration warning. The slow retry means interval choice alone is insufficient. For future runs, retain separate submission, admission, GC, snapshot and device timing before diagnosing pauses. This longer run uses stock headers. The successful longer observation leaves the shorter missed restart in the record.

## Signed restart under continuing demand

The [candidate run](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53279537664/job/164998821924) used the same node binary and Cabal plan as the [30-epoch replay](replay-evidence.md). The producer and relay agreed byte for byte on **8,201 signed blocks**, ending at private slot 152,708. All 11 observed epochs included Plutus V2 spends. The independent checker verified 63,250 current and forecast pool openings and rejected 442,750 mutations. The runner downloaded the archive by ID, verified the upload digest and reproduced the original summary and producer events.

| Observation | [Stock](../results/qualification/sustained/extended.json) | [Signed candidate](../results/qualification/sustained/signed-extended.json) |
| --- | ---: | ---: |
| Transactions included | 101,369 | 101,369 |
| Script spends | 32,925 | 32,925 |
| Producer height at confirmed stop | 2,649 | 2,624 |
| Producer height at restart request | 3,176 | 2,720 |
| Transactions during confirmed outage | 17,134 | 2,269 |
| Script spends during confirmed outage | 7,858 | 939 |
| Producer height at socket reopening | 4,324 | 3,374 |
| Transactions after socket reopening | 41,312 | 65,522 |
| Script spends after socket reopening | 10,731 | 19,136 |
| Final relay height | 8,205 | 8,204 |
| Maximum scheduled backlog | 671 | 422 |
| p99 inclusion lag in producer blocks | 8 | 6 |
| Slow submissions retried | 1 | 2 |

The signed producer crossed from epoch five to six during the confirmed outage. We exclude the time between the restart request and socket reopening from both activity counts. Opening the socket precedes the end of catch-up. The relay's reproduced chain establishes recovery. The backlog reached zero by the end of demand in both runs.

The [signed event record](../results/qualification/sustained/signed-extended-snapshots.json) contains ten completed snapshot writes totaling 274.098 seconds during 1,526.560 seconds between observed endpoints. The maximum write duration was 31.522 seconds. Two transactions received explicit slow-submission rejections after 5.575 and 5.626 seconds. Both succeeded on retry and appeared at heights 3,331 and 5,059.

### When retries appeared on chain

Across the four runs with producer event records, all nine retried transactions appeared in adopted blocks during completed snapshot writes. To reproduce this observation, number completed writes from one and compare each retry's adoption timestamp with every write's half-open interval from start to completion. The original stock run yielded writes 32, 32, 33, 34, 35 and 36. The shorter sensitivity trial had no retries. Extended stock yielded write 7 and extended v2 yielded writes 6 and 8.

This observation concerns **successful inclusion**. It cannot locate the start of admission or identify the cause of a previous timeout. We lack equivalent timestamps for the complete population of successful transactions. Hosts, leader schedules and outage lengths differ. The observations support collecting synchronized admission, runtime, disk and snapshot traces in a controlled pilot. They cannot measure incremental v2 overhead, establish that changing snapshot frequency fixes slow submissions or justify a wire-format change.

## Recheck or run

Install the repository dependencies. The first command verifies all four retained timing and adoption series. It checks the producer policy, event ordering, slot and transaction counts, retry identities, and whether script traffic followed the cold restart. For a fresh stock run use the Linux 11.2.4 executables, newly generated keys and an empty output directory. An empty post-restart interval is recorded as a failed coverage condition. The diagnostic reports it even when every transaction was included.

```sh
python3 readiness/snapshot_pressure.py --compare
python3 readiness/snapshot_pressure.py short --run "$NODE" "$CLI"
python3 readiness/snapshot_pressure.py short
python3 readiness/snapshot_pressure.py long --extended --run "$NODE" "$CLI"
python3 readiness/snapshot_pressure.py long --extended
```

The signed exercise uses the [candidate workflow](../.github/workflows/candidate.yml). It requires the same tool identities as the combined run. The two nodes must match, the relay must miss a boundary and the producer must include script spends both during the confirmed outage and after the socket reopens. A run without that coverage fails even if all transfers eventually appear. The workflow retains available network observations on failure. To reprocess a completed trial, use its original private suite and extracted `v2-extended` archive.

```sh
gh workflow run candidate.yml --ref main -f extended=true
python3 readiness/snapshot_pressure.py "$EXTENDED" --extended --suite "$SUITE"
```

The [receipts](../results/qualification/sustained/evidence-extended.json) bind the extended summaries, epoch progress, timing records and original signed archives. Check the compact records directly or [save the original ZIPs](sustained.md#preserve-the-original-archives) for independent reprocessing.

```sh
python3 readiness/sustained_evidence.py --extended
python3 readiness/sustained_evidence.py --extended --save-zips extended-zips
python3 readiness/sustained_evidence.py --extended --zips extended-zips
```
