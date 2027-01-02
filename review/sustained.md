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
