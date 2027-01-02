# V2 paired performance study

**No production observations have been admitted.** [The analysis program](../readiness/v2_bounds.py) checks the arithmetic and experimental records. The [test suite](../readiness/test_qualification.py) exercises synthetic timings and archived host probes. The historical replay and the small loopback trial measure different things. Neither can supply the required network synchronization times.

The [clock calibration](node-clocks.md) checks which parts of block production and ledger application are covered by existing traces and a separate diagnostic overlay.

The [four runs](node-clocks.md#four-live-networks) recorded several differences larger than the target limits. Preserve every block in the primary analysis. Before a qualification study, separately specify the intervals for preparing transactions, assembly through the signed header hash, full ledger application, initial synchronization and branch changes. Include cold starts, epoch transitions, reward timing and naturally distributed traffic. The [clock reader](../readiness/v2_clock.py) is restricted to single-block suffixes on a connected chain. It cannot supply measurements for batched synchronization or fork switching.

## Study design

Freeze one candidate and one upstream executable, their original Cabal plans, the observer patch, the traffic and fault schedules, the measurement definitions and the analysis plan before evaluation. Compare unmodified upstream with the honest v2 node. Use the same optimized toolchain, RTS options, initial state, isolation, network conditions and workload on both sides of each pair. Record an instrumented control separately to estimate measurement bias. Include both orderings on each independently allocated host.

Use a pilot from independent runs to choose the number of **pairs**, then freeze the sample size and the random seed. For each pair, measure elapsed synchronization time over the same range of block heights and starting conditions. Include network transfer and validation. Record peak resident bytes from the same node process role. Measure forging from the start of block assembly through signing, and validation from the start of header checks through completion of block application. Publish exact clock sites and raw events. Use monotonic wall clocks in nanoseconds. Keep slow and boundary samples. Predeclare how fault intervals and missing events affect each workload and keep all failures. Include enough traffic and independent runs to characterize the tails.

For each run, take the nearest-rank p99 at rank `ceil(0.99 n)` separately for forging and validation. For each pair, subtract upstream p99 from candidate p99. For synchronization and peak RSS, divide the difference by that pair's upstream measurement and multiply by 100. Keep these ratios as exact fractions. Individual blocks in a process share runtime and cache history.

The estimand is the median paired effect for each metric within a hardware class and workload. For `n` independent pairs, choose the smallest rank `r` with `Pr[Binomial(n, 1/2) < r] >= 0.95`. The r-th smallest effect is the distribution-free one-sided upper confidence bound. With eight pairs the rank is seven and the exact coverage is 247/256. Four pairs cannot give a finite 95% bound. Ties at the threshold do not pass. Each synchronization bound must be below 1%, each peak RSS bound below 2% and each latency bound below 1,000,000 ns. Report all strata and observed misses. No pooling can rescue a failed stratum.

The sign calculation assumes independent paired effects with a common median within each stratum. Host reuse, drift or order effects can violate that assumption. Examine effects by host, order and time, repeat on independent allocations and withhold a qualification claim if dependence remains. These are marginal 95% bounds. They do not form a simultaneous 95% confidence region. The [CIP](https://github.com/jtranq/CIPs/blob/c94cc2cb3f04ece726448f1cd6c7baefdd6e8dcc/CIP-consensus-commitments/README.md#acceptance-criteria) specifies the median paired increase. Agreeing on workload classes, measurement sites and the confidence procedure would help different implementers compare results.

### Dependence within hosts

The [auditor](../readiness/v2_bounds.py) also records the median paired effect by host and by which arm ran first. For a sensitivity analysis, it gives each host one vote using its median and applies the same order-statistic calculation across hosts. This changes the estimand to the median of host medians. The result depends on independent host allocations and does not repair bias from shared hardware or traffic.

The [synthetic regression test](../readiness/test_qualification.py) repeats four measurements on each of two hosts. Each host reports 0% added sync time with stock first and 0.5% with the candidate first. The nominal eight-pair upper bound clears 1%, even though the ordering perfectly predicts the change. Each host median is 0.25%. Two independent host observations give no finite 95% sign bound. Inspect the `hostSensitivity` section of every stratum before interpreting `allBoundsBelowLimits`. This synthetic example illustrates the risk of treating repeated measurements as independent evidence. It supplies no production observation.

## Precision planning

For illustration, if the true probability that one paired effect falls strictly below its limit is `p`, the probability that the upper bound clears it is `Pr[Binomial(n, p) >= r]`. With two hosts and balanced order, the following are the smallest multiples of four attaining at least 95% probability for a single metric under that model.

| Assumed p | Pairs | Rank | Probability |
| ---: | ---: | ---: | ---: |
| 0.70 | 72 | 44 | 95.95% |
| 0.80 | 28 | 19 | 96.09% |
| 0.90 | 16 | 12 | 98.30% |

These are scenarios for study design. They supply no estimate of the candidate's speed. Recompute them with the repository requirements installed.

```sh
PYTHONPATH=readiness python3 - <<'PY'
from fractions import Fraction
from v2_bounds import design
for p in (7, 8, 9):
    print(design(Fraction(p, 10)))
PY
```

## Reproducible records

Register a UTF-8 JSON plan. Use lowercase 64-digit SHA-256 hex strings. Retain its own hash independently and publish the plan before starting confirmatory runs. Treat JSON numbers for clock readings as integers throughout.

| Plan field | Contents |
| --- | --- |
| `source` | Digest of [Commitment.hs](../devnet/v2/Commitment.hs) from the [candidate identity](qualification.md#candidate-identity) |
| `seed`, `pilot` | Random 32-byte seed in hex and digest of the independent pilot |
| `builds` | Map with `stock` and `candidate`. Each contains `binary` and `plan`, the digests of `honest` and `honest.plan.json` |
| `hardware` | Map by class. Each contains `hosts` with distinct IDs, `arch`, `cpu`, `kernel` and `governors` matching the [host monitor](../readiness/qualification_host.py) |
| `workloads` | Map by workload. Each contains `input`, the digest of its frozen manifest, expected counts `forged` and `validated`, and `pairsPerHost` mapping every class to a positive even count |

Generate the order once. In plan order, each group, workload and host receives its own deterministic SHA-256 shuffle of the two possible arm orders, using the preregistered seed. Avoid data-dependent exclusions, replacements or stopping early. If an allocation fails, preserve the partial series, report the cause and treat the study as incomplete.

```sh
python3 readiness/v2_bounds.py plan.json "$PIN" > schedule.jsonl
python3 readiness/v2_bounds.py plan.json "$PIN" \
  --audit "$STOCK" "$BUILD" runs.jsonl.gz \
  --replay "$REPLAY" "$DB" "$PREP" "$CONFIG" \
  --private "$FORK_RESULTS" "$RELAY_RESULTS" > bounds.json
```

Each line of the gzipped JSONL input describes one run. Store the exact five-element schedule array in `key`, its matching build object in `build` and its workload hash in `input`. Include `status` (`ok` only for a completed, correct run), `receipt` (unique digest of the raw run archive), `before` and `after` host samples, the complete outer `monitor` sample array, `sync` as a two-element start and end array, `peakRssBytes`, and unfiltered duration arrays `forgeNs` and `validationNs`. All timing values use nanoseconds. Keep the clock domain and configuration fixed per host. The program rejects duplicate JSON keys, reused receipt digests, changed arm order, missing records, invalid monitoring and mismatched builds. A completed report above any limit or without a finite bound exits nonzero.

The optional `--private` link reads the [fork](qualification.md#competing-forecasts) and [relay](qualification.md#three-node-script-and-relay-trial) archives. It checks both node and plan hashes against the study, matches the CLI, checks the fork's analyser, plan and lifecycle executable against the build directory and rechecks both branches, the private replay boundary and the relay history. The report includes the scale and rollback depth. A null `linkedPrivate` means these checks were omitted. Even with this link the operator must demonstrate sustained production load and live fault recovery separately.

The optional `--replay` link requires the monitored replay directory, ChainDB, preparation directory and mainnet configuration from the [full replay procedure](qualification.md#full-validation-replay). Keep the candidate node, the diagnostic analyser, their plans and both [source receipts](qualification.md#canonical-commitment-field) in the build directory. The paired audit checks the node receipt even when no replay is linked. The audit verifies these four identities, the native snapshot, preparation log, config, observer patch, analyser log, CSV, trace, monitor and validation commands. It reads the historical blocks again to recompute every commitment and requires the resulting summary to match byte for byte. The audit never replaces a missing summary. Keep the input directories immutable while checking. A null `linkedReplay` marks a standalone statistics calculation. Independently verify the allocation records, source provenance, pilot independence, events, workload realism and raw receipt contents. Their digests cannot establish those facts. A statistical report alone cannot certify a release.
