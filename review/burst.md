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

These stock headers have no v2 extension. Only the signed tests can demonstrate rejection of an absent or incorrect commitment on the candidate. A high per-block volume on loopback leaves multi-host operation, natural mainnet slot timing and independent operator participation open.

## Reproduce

Use the [same dependencies and node build](sustained.md#reproduction). Keep node and CLI paths absolute. Each new run requires a fresh output directory. The workflow retains the public data from the three signed cases, downloads it by archive ID, checks the upload hash and repeats the audits against its private suite.

```sh
python3 -m unittest discover -s readiness -p test_qualification.py -k Sustained.test_burst -v
python3 readiness/v2_burst.py pilot partition --pilot --run "$NODE" "$CLI"
python3 readiness/v2_burst.py pilot partition --pilot
gh workflow run candidate.yml --ref main -f burst_faults=true
for mode in missing incorrect partition
do
  python3 readiness/v2_burst.py "$BURST/$mode" "$mode" --suite "$SUITE"
done
```
