# Where to measure node latency

The [CIP](https://github.com/jtranq/CIPs/blob/c94cc2cb3f04ece726448f1cd6c7baefdd6e8dcc/CIP-consensus-commitments/README.md#acceptance-criteria) sets limits on **added** p99 forging and validation latency. A measurement needs a precise start and stop, the same workload on upstream and v2, and independent pairs for the [statistical bounds](statistics.md). This diagnostic examines the first issue.

## Stock preflight

On 2 January 2027, two Linux 11.2.4 release nodes agreed on 1,033 blocks across four private epochs. The nodes started with 150,000 outputs and 2,875 pool registrations. The producer scheduled the first 1,024 [traffic rows](../results/readiness/traffic.csv), including 8,919 transfers and 2,230 Plutus V2 spends. Both nodes ran on the same shared host with 5 ms slots, two RTS capabilities each, a 1,536 MiB heap limit each, 14,000 slots per epoch and one epoch between scheduled snapshots. A direct loopback connection linked them. The [retained series](../results/qualification/clocks/pilot.cbor.zst) contains the summary and timestamps for every measured block.

| Machine log interval | Median, ms | p99, ms | Maximum, ms |
| --- | ---: | ---: | ---: |
| Mempool snapshot to forged block | 0.208 | 2.008 | 5.606 |
| Leader decision to forged block | 0.966 | 20.030 | 128.288 |
| Producer ledger push to valid candidate | 2.706 | 40.037 | 266.970 |
| Relay ledger push to valid candidate | 2.660 | 53.571 | 173.989 |

Both forging rows end at the same event for each block. The [pinned forge path](https://github.com/IntersectMBO/ouroboros-consensus/blob/88ae3dbc203891130b77247d9efd0f5606da1533/ouroboros-consensus-diffusion/src/ouroboros-consensus-diffusion/Ouroboros/Consensus/NodeKernel/Forge.hs#L103-L149) emits its mempool snapshot trace after ticking the ledger and selecting transactions. The later start omits both. Percentiles of different intervals cannot be subtracted to estimate the p99 of the omitted work.

The [ledger push trace](https://github.com/IntersectMBO/ouroboros-consensus/blob/88ae3dbc203891130b77247d9efd0f5606da1533/ouroboros-consensus/src/ouroboros-consensus/Ouroboros/Consensus/Storage/LedgerDB/Forker.hs#L382-L396) occurs per block. The [valid candidate trace](https://github.com/IntersectMBO/ouroboros-consensus/blob/88ae3dbc203891130b77247d9efd0f5606da1533/ouroboros-consensus/src/ouroboros-consensus/Ouroboros/Consensus/Storage/ChainDB/Impl/ChainSel.hs#L1304-L1352) occurs after validating a suffix and running the success continuation. It can cover multiple blocks and chain selection. This preflight accepted only single-block suffixes with uniquely matched starts and ends. UTC log timestamps can move with the wall clock. The preflight supplies no v2 observation.

## Diagnostic clock sites

The [optional overlay](../readiness/node-clock.patch) applies to both pinned Consensus trees. The [build script](../readiness/node-clock.sh) checks clean sources, preserves the original executables and plans, records the two modified source hashes and restores the overlays. It creates separate binaries named `clocked`. These are diagnostic tools. The [upstream patches](upstream.md) and release qualification set remain unchanged.

* After the leadership check, start a monotonic clock immediately before ticking the ledger. Take a second reading just before the call to forge the block. Stop after forcing its signed header hash. This includes selection, forker release and hashing. The second reading separates preparation from assembly. Forecasting the ledger view and determining leadership precede this interval.
* Start the validation clock after the push trace and immediately before `applyThenPush`. Stop when that invocation returns. This includes table reads, ticking, the extended ledger's header and body checks, and pushing the successful state. Resolution of a block reference is recorded separately from application by value. Earlier network header checks, the chain selection continuation, propagation and settlement are outside the measurement.
* Emit the block identity, path and readings in one RTS user event after the stop. Match by role, slot and full header hash. Require each measured header on both chains. Reject missing or repeated observations, failed validation, reapplication, ambiguous UTC intervals and reversed clocks. Measure the first 1,033 blocks with no warm-up exclusion. Keep epoch boundaries and slow blocks. Only the selected time and block fields from the logs leave the temporary network.

The [driver](../readiness/v2_clock.py) runs upstream, instrumented v2, instrumented upstream and v2 in that order. The isolated trials reuse one temporary test fixture to keep the initial funds and signed transactions identical. Each has a new start time and separate databases. Compare complete headers and commitment roots within each network. Compare package plans, payment order and initial funds across runs. Different start times can change slots, block packing and epoch membership. All binaries use the same RTS settings with event logging enabled.

Instrumentation can move evaluation and change scheduling or allocations. Validate each clock site with maintainers and quantify measurement bias before freezing the study design. One shared host cannot qualify production performance. No calibration observation enters the paired bounds.

## Reproduce

Install the repository Python dependencies. For the local pilot use absolute paths to the pinned Linux 11.2.4 node and CLI. Use new directories for each run.

```sh
python3 readiness/v2_clock.py --pilot
python3 readiness/v2_clock.py new-pilot --run-pilot "$NODE" "$CLI"
python3 -m unittest discover -s readiness -p test_qualification.py -k NodeClocks -v
gh workflow run candidate.yml --ref main -f clocks=true
```

The [candidate workflow](../.github/workflows/candidate.yml) builds both nodes on a single Ubuntu runner, applies the measurement overlay, runs the four networks, saves public observations and rechecks the downloaded ZIP by ID and digest. For manual runs, start with the existing [combined v2 build](combined.md) and the pinned upstream build from `bash devnet/build.sh "$STOCK" upstream`. Keep the complete checkout and original plan for each.

```sh
bash readiness/node-clock.sh "$V2" v2
bash readiness/node-clock.sh "$STOCK" upstream
python3 readiness/v2_clock.py new-clocks --run "$STOCK" "$V2" "$CLI"
python3 readiness/v2_clock.py new-clocks --recheck
```
