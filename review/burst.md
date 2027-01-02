# Faults under concentrated script demand

This exercise uses 1,024 consecutive rows from the [sustained demand trace](sustained.md). The driver needs a wrong-answer control on the second transfer. Starting at row 2,560, it takes the first row where the rounding rule schedules that invocation after the collateral-creating transfer. This puts the beginning at row 2,597, offset 92,709 in the original [stock history](replay-evidence.md#independent-control-from-the-unmodified-checkpoint). The selection was made after inspecting the history.

| Measure | Reference |
| --- | ---: |
| Mainnet slot range | 192,994,075–193,015,096 |
| Transactions | 34,545 |
| Median and p99 transactions per block | 33 and 74 |
| Blocks without transactions | 7 |
| Transaction bytes | 52,070,541 |
| Block bytes | 52,932,385 |
| Declared execution steps | 9,891,104,140,121 |

The generator requests 9,891,050,000,000 steps in 15,217 Plutus V2 spends. It replaces 34,545 dormant outputs with separately funded one-use enterprise keys. Each transaction spends two inputs. The same signed transaction identifiers cannot be reused between trials with fresh genesis keys. The demand and script scheduling rules are reproducible.

## What the tests require

The [signed rejection tests](../readiness/v2_burst.py) leave the validator unchanged. Each separate faulty producer omits the field or commits to an incorrect forecast on transaction-bearing blocks in private epoch two. The observer recomputes the correct commitments and expects the first invalid hash and its exact parent, including when the epoch starts with empty blocks. The validating node must stop at the parent and report the commitment error. Counts after that point measure only the faulty producer's branch.

The [partition](../readiness/v2_partition.py) splits two producers after a common prefix. On the shorter branch, a different payment spends the same initial input without changing delegated stake. On the longer branch, the first payment also consumes a one-use input. The auditor requires the shared input, distinct transaction IDs and a change in promoted stake. The smaller pool crosses two boundaries before reconnecting as a relay. The audit follows ancestry on both branches, checks the selected chain against the winning producer and requires additional script traffic after reopening. These are observations of rollback and chain selection. No settlement threshold follows from this experiment.

## Stock partition pilot

The [summary](../results/qualification/burst/pilot.json) and [block series](../results/qualification/burst/pilot.bin.zst) cover the 150,000-output Linux 11.2.4 pilot with 5 ms slots, a 24-second lead and a 90.84 ms loopback round-trip target. After five common blocks the smaller producer extended the losing branch to height 69 in epoch two. The recovering peer rolled back 65 blocks. The first observed switched tip was height 114 in epoch zero. It then reproduced the 1,033-block measured prefix through slot 44,576. Another 13,503 transfers were included after the relay socket reopened. The backlog peaked at 130 and 33 transfers remained due after the last demand row. All were included within the following eight blocks.

These stock headers have no v2 extension. The pilot tested the partition procedure.

## Signed full-size trials

The [2 January 2027 candidate job](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53269919548/job/164967884205) used the [same node and plan](combined.md) as the 30-epoch replay. Each of the three isolated networks started with 10,734,520 outputs and 2,875 pools on one Ubuntu runner. Each producer's measured chain included 34,545 transfers and 15,217 Plutus V2 spends in 1,033 blocks. All three queues drained by the last demand row. The workflow retrieved the original ZIP, checked its SHA-256 and reproduced the three summaries.

| Observation | [Missing field](../results/qualification/burst/missing.json) | [Incorrect forecast](../results/qualification/burst/incorrect.json) |
| --- | ---: | ---: |
| First invalid slot | 28,040 | 28,018 |
| First invalid height, starting at zero | 681 | 633 |
| Transactions in that block | 51 | 27 |
| Last accepted height | 680 | 632 |
| Accepted transactions | 20,969 | 19,282 |
| Accepted script spends | 9,542 | 8,803 |
| Faults on the producer's branch | 150 | 171 |
| Peak scheduled backlog | 112 | 115 |
| Slow submissions retried | 4 | 0 |

Both 10 ms slot trials stopped the validating peer at the exact parent of the first faulty block with `InvalidCommitment`. The producer continued across five private epochs. The fault totals are counts on the isolated producer's chain. Each validator demonstrated one first rejection. Neither validator adopted the later descendants.

In the [partition](../results/qualification/burst/partition.json) with 20 ms slots and security parameter 1,350, the producers shared five blocks. The losing branch reached height 81 at slot 28,641 in epoch two. The peer discarded **77 blocks**. The first switched tip observed was height 116 in epoch zero. The winning producer was at height 808 when the socket reopened. Another 7,874 transfers including 3,172 script spends followed. The peer reproduced the entire measured prefix through height 1,032 at slot 43,810, including both winning distributions, and reached height 1,033. The independent checker verified 23,000 pool openings and rejected 161,000 mutations across the four winning epochs. Peak backlog was 78 with no submission retries.

The [receipts](../results/qualification/burst/evidence.json) pin both ZIPs and the exact job. The compact series independently check per-block demand and the accepted prefix counts. Reconstructing the commitments and branch histories needs the full observations. The live nodes performed consensus signature checks. These tests use delayed loopback TCP, two synthetic scripts and a selected interval. They leave independent hosts, natural slot timing, production traffic diversity and public activation open. No paired overhead estimate or change to the 34-byte field follows.

## Reproduce

A [fresh runner](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53279537619/job/164998821309) reproduced the evidence after retrieving both original ZIPs. A second pass used those files locally with the workflow token removed.

Use the [same dependencies and node build](sustained.md#reproduction). Keep node and CLI paths absolute. Each new run requires a fresh output directory. The workflow retains the public data from the three signed cases, downloads it by archive ID, checks the upload hash and repeats the audits against its private suite.

```sh
python3 -m unittest discover -s readiness -p test_qualification.py -k Sustained.test_burst -v
python3 readiness/sustained_evidence.py --burst
python3 readiness/sustained_evidence.py --burst --save-zips burst-zips
python3 readiness/sustained_evidence.py --burst --zips burst-zips
python3 readiness/v2_burst.py pilot partition --pilot --run "$NODE" "$CLI"
python3 readiness/v2_burst.py pilot partition --pilot
gh workflow run candidate.yml --ref main -f burst_faults=true
for mode in missing incorrect partition
do
  python3 readiness/v2_burst.py "$BURST/$mode" "$mode" --suite "$SUITE"
done
```
