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
