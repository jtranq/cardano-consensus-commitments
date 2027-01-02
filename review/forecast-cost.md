# Cost of computing a pool distribution commitment

The first block after an epoch boundary needs a fresh forecast. [Node clocks](node-clocks.md) measured 3.110–3.664 ms for signed header assembly on three such blocks. How much time and allocation does one complete pool map take once its entries are available? Can we reduce that work without changing the CIP, holding onto a snapshot or introducing a second cache?

## Controlled comparison

The [driver](../readiness/forecast_cost.py) checks the SHA-256 of the [candidate module](../devnet/v2/Commitment.hs), copies its distribution function verbatim and generates one variant with a different parent expression. It also compiles three [streaming alternatives](../readiness/forecast/Carry.hs). The diagnostic executable shares the candidate's compiler, dependency versions and flags for the selected libraries. It uses a separate Cabal project and leaves all node code unchanged.

| Method | Traversal | Parent bytes | Leaf bytes |
| --- | --- | --- | --- |
| reference | Sorted list, pair successive levels | Append twice | Concatenate fields |
| concatOnly | Same | Concatenate once | Concatenate fields |
| carry | One ordered map fold | Append twice | Concatenate fields |
| concatParents | One ordered map fold | Concatenate once | Concatenate fields |
| packed | One ordered map fold | Concatenate once | Fill a 77-byte buffer by index |

After processing the first *n* entries, the fold holds one complete subtree for each set bit of *n*, smallest first. Each new leaf starts at height zero. A set bit at the current height means that the previous complete tree is the left child. Combining it with the new right child clears that bit and advances one height. The first clear bit takes the result. At the end, fold the remaining subtrees from right to left, promoting the right subtree unchanged across missing heights. This is the same odd-node rule as the level implementation. The fold counts the ordinal and sums stake in map order. It preserves the separate ledger denominator even when the sum is zero. No peak or leaf survives in the cache.

## Equivalence for every list length

The [Coq proof](../formal/Forecast.v) quantifies over any type, ordered list of leaves and binary function. It assumes no associativity, commutativity or cryptographic property. The theorem `forecast_equivalence` proves that the compact stack succeeds, returns the same top as repeated adjacent pairing, and omits the top only on an empty list. After any prefix of length *n*, the number of stored digests *s* satisfies **2^s ≤ n + 1**. At 2,875 pools that gives at most eleven completed subtree roots. This is a bound on the stack after a step, excluding the input, temporaries and runtime memory.

The proof first inserts leaves into a list with explicit empty heights. Feeding two siblings at an empty height has exactly the effect of inserting their parent one height higher. A final unmatched leaf can be folded straight into the accumulator. A second induction removes all empty heights, using the low bit of the prefix count and integer halving to guide insertion. The proof rules out an attempt to pop an empty stack and shows that a budget of one reduction round per leaf suffices for the reference.

Run `bash formal/check-forecast.sh` with Coq and its standard library. With Coq 8.20.1, the theorem was closed under the global context and `coqchk` rechecked the compiled proof. Two separate mutations failed at the expected unification steps when the streaming insertion swapped siblings and when the level reduction duplicated the last orphan.

This is a hand translation of the tree algorithms. The connection to the Haskell code requires the same ascending map order, leaf encodings, parent encodings, counts, stake totals and denominator. The natural-number count must fit in Word64, as it does for a map whose size fits in a signed 64-bit Int. The proof does not verify library code, compiler output, the separate packed leaf encoder or the validity of ledger inputs.

## Reproduction

Use the [candidate workflow](../.github/workflows/candidate.yml) with the `forecast_cost` input, or the same checkout and build path as the [combined v2 job](combined.md) with a fresh output directory. The run checks the original producer and Cabal plan against the combined build, including the input receipt. An exact binary and plan match can depend on build paths. The workflow downloads both result files and checks their contents after verifying the upload digest.

```sh
V2_LATE_CONTROLS=true bash devnet/build.sh "$V2" v2 --negative
bash readiness/forecast/build.sh "$V2"
python3 readiness/forecast_cost.py new-forecast --run "$V2"
python3 readiness/forecast_cost.py new-forecast
```

The [history driver](../readiness/native_history.py) supplies 32 maps for epochs 639 through 670, with 90,680 rows. Eleven come directly from archived state and the rest use reconstructed entries. Four additional cases substitute VRF keys early. Another 146 synthetic maps cover every size through 130, including empty and all-zero stake, and sizes immediately below, at and above powers of two through 4,096. Two Python implementations must agree on the expected digest for each map.

The [native executable](../readiness/forecast/Main.hs) decodes and forces the maps before the clock starts. A corrupted expected digest must abort preflight without producing any rows. The real run checks all 910 combinations, requests a major collection, then times only the historical maps. Each map receives all 120 permutations of the five methods, with the starting order offset by map and the first map rotated by round. Each invocation must produce the correct digest. The runtime uses one capability, statistics enabled and a 4 MiB nursery.

Each big-endian record contains the map and method indices (two 32-bit words), monotonic elapsed nanoseconds and calling-thread allocation bytes (two 64-bit words), collection and major collection counts (two 32-bit words), elapsed collection nanoseconds (64 bits) and the 32-byte result. The clock wraps forced evaluation. The counter reads span a slightly wider interval. Summaries include all calls, nearest-rank p99, medians per map relative to the reference, and separate no-collection observations. A collection can be triggered by work left by a preceding call. Keep it in the primary result.

Repeated calls in one process share CPU, heap and warmed maps. They do not provide independent node trials. These numbers exclude Ledger evaluation, the rest of header assembly and signing. Allocation does not measure resident memory. Any change to the candidate needs new end-to-end evidence on the changed binary.

## Experiment log

The [first build](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53301861725/job/165069284618) passed the private and activation checks before failing in the new diagnostic. The pinned Ledger declares `type data KeyRole`, so the leaf signature needs `KeyHash StakePool`. GHC 9.6.7 rejected a promotion tick on that type. No measurements were made.

For each comparison, also group calls on the same map in the same round. Check the median paired difference separately when the alternative ran earlier and later, with 1,920 comparisons per order. Compare the five positions separately by subtracting each arm's median at the same position. This can expose scheduling effects hidden by an overall median.

## First native result

The [second job](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53304796686/job/165078469489) on 2 January 2027 used an x86-64 Azure runner reporting AMD EPYC 9V45, GHC 9.6.7 and Cabal 3.12.1.0. The original producer and plan matched [the combined job](combined.md). A separate executable `44bf3030…` rejected the altered digest and passed the 910 preflight checks. All 19,200 timed calls returned the expected roots. The runner downloaded the two files and rechecked them. The [receipt](../results/qualification/forecast/evidence.json) records the archive digest and both file hashes. The [summary](../results/qualification/forecast/summary.json) and [compressed rows](../results/qualification/forecast/timings.bin.zst) were recovered from the job log against both sets of hashes.

| Method | Median, ms | p99, ms | Maximum, ms | Median allocated bytes | Calls with GC / 3,840 | Major GCs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| reference | 1.338 | 1.560 | 22.728 | 5,200,976 | 3,840 | 1 |
| concatOnly | 1.326 | 1.514 | 2.734 | 5,178,368 | 3,840 | 0 |
| carry | 1.244 | 1.515 | 13.375 | 4,658,296 | 3,840 | 1 |
| concatParents | 1.251 | 1.534 | 3.140 | 4,635,664 | 3,840 | 0 |
| packed | 1.265 | 1.486 | 2.645 | 3,120,192 | 2,876 | 0 |

All four alternatives had lower medians on all 32 maps. For the single expression change the smallest difference was only 46 ns. Its paired median was **20.6 µs slower** when run before the reference and **40.7 µs faster** when run after it. Treat that speed advantage as uncertain.

The ordinary streaming fold saved 7.0% of the overall median time and 10.4% of median allocation. It beat the reference in 3,065 of 3,840 paired calls. But its median in **first position** on a map was 18.2 µs slower than the reference in first position. At each of the next four positions it was 89.9–94.3 µs faster. A boundary normally evaluates a new map once. Repeated access may favor a different implementation. The packed encoder saved 40.0% of the reference's median allocation but was slower overall than the ordinary fold. Only the packed method produced calls without a collection in this configuration.

## Reuse and nursery controls

Cross immediate map reuse with two nursery sizes in four fresh processes using the identical diagnostic binary and plan. Run the immediate schedule with a 4 MiB nursery, the rotated schedule at 4 MiB, the rotated schedule at 32 MiB, then immediate reuse at 32 MiB. This fixed order leaves potential process drift. The 32 MiB setting also appears in the [replay command](../readiness/v2_window.py). Keep one capability and all other runtime options fixed. Rotation interleaves the 32 maps between methods, preserving the full sequence of methods for each epoch. At least 30 other calls separate visits to the same map. This does not force a hardware cache miss or reproduce the first evaluation of a lazy ledger snapshot.

The current workflow runs all four controls with `forecast_cost` selected. The first experiment alone can still be reproduced with the original commands above. Run the first command below to check the retained first measurement offline. The following commands create and check a fresh set of controls.

```sh
python3 readiness/forecast_cost.py
python3 readiness/forecast_cost.py new-controls --controls --run "$V2"
python3 readiness/forecast_cost.py new-controls --controls
```

### Control results

The [control job](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53307956228/job/165088384190) used the same diagnostic and candidate binary hashes and plans on another Azure runner reporting AMD EPYC 7763. Both checks of all four processes passed. All **76,800** timed digests matched. Run `python3 readiness/forecast_cost.py --controls` to regenerate the results from the [eight retained files](../results/qualification/forecast/controls/evidence.json). Each cell below shows median and p99 milliseconds across 3,840 calls with collections included.

| Order and nursery | reference | concatOnly | carry | concatParents | packed |
| --- | ---: | ---: | ---: | ---: | ---: |
| Same map, 4 MiB | 2.198 / 2.395 | 2.222 / 2.420 | 2.077 / 2.273 | 2.085 / 2.289 | 2.071 / 2.282 |
| Rotate, 4 MiB | 2.236 / 2.422 | 2.263 / 2.416 | 2.175 / 2.291 | 2.181 / 2.315 | 2.154 / 2.272 |
| Rotate, 32 MiB | 2.435 / 2.754 | 2.479 / 2.810 | 2.296 / 2.488 | 2.304 / 2.479 | 2.225 / 2.396 |
| Same map, 32 MiB | 2.363 / 2.654 | 2.406 / 2.724 | 2.223 / 2.430 | 2.233 / 2.437 | 2.163 / 2.352 |

* The single parent change was slower by median on **every** map in these four runs. The direction reversed between machines. Do not recommend it as an isolated speed change.
* The ordinary streaming fold was faster by median on every map in all four configurations. Its advantage over the reference on paired calls fell from 118.2 to 60.8 µs with rotation at 4 MiB. At 32 MiB it went from 143.4 to 138.9 µs. At 4 MiB with rotation the paired effect was −62.4 µs when the fold ran earlier and −59.2 µs when it ran later. Its maximum in that process was **30.866 ms**, with two major collections across all its calls.
* Packed encoding had the lowest overall median in each control. It allocated 3,120,192 bytes at the median against about 5,201,000 for the reference. Its maximum reached 31.572 ms under immediate reuse at 4 MiB. Fewer collections did not guarantee shorter calls. With rotation the reference had a collection in 3,840 calls at 4 MiB and only 588 calls at 32 MiB, yet its median increased.

### Recommendation for Consensus review

Trial the ordinary fold first. It keeps the existing field encoders and avoids duplicating field offsets in consensus code. The [optional patch](../upstream/forecast.patch) specializes the ordinary fold to the v2 leaf and parent, inlines the leaf assembly and uses a guarded nonempty pattern for the carry. The unreachable missing-subtree case has no partial function. The [tree proof](#equivalence-for-every-list-length) shows why that case is unreachable in the model. The diagnostic and the new node are separate builds. The timings above apply only to the diagnostic. Check standalone and whole-node allocation, full replay, branch switching, peak RSS and boundary latency before considering a replacement.

There is no evidence here for relaxing the CIP timing limit or changing the header format. Preserve the 34-byte field. Do not subtract a microbenchmark time from the clock study or assume recurrent pressure from a root normally computed once per epoch. The first post-transition block should remain a separate operational measurement.
