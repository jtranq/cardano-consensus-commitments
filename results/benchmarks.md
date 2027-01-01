# Benchmark appendix

See the [project README](../README.md) for the proposal and the [reproduction guide](../review/reproduction.md) for prerequisites. This record preserves the inputs, measurements, failed runs and methods for each version. Each trial describes the code and limitations at the time it ran. Run commands from the repository root unless a command changes directories. Use separate working directories for different builds.

The first format includes UTxOs. The [transaction and stake format](#research-encoding-v1) underlies the v1 trials. The [v2 trial](#forecasting-the-next-issuer) adds the next distribution and both snapshots’ VRF hashes. The [two-header example](#check-two-headers-without-running-a-node) verifies an epoch change without downloading a ledger snapshot.

[Acceptance criteria](#acceptance-criteria) · [Incomplete trials](#limits-of-the-review-evidence) · [Evidence by build](#evidence-by-build) · [Figures](#performance-and-coverage-figures) · [Research history](#research-history) · [Experiment index](#experiment-index)

## Acceptance criteria

The check marks below record results on the linked v1 workloads. No v1 performance result qualifies v2. The results span several prototypes. Before activation, one integrated candidate must meet all of these proposed criteria. The performance targets below apply separately to each workload and hardware class.

### Correctness, recovery and storage

- [x] Match transaction, stake and combined roots in [independent Haskell and Python implementations](#encoder-replay-results) across 638,103 mainnet blocks. Both used ledger-supplied pool weights.
- [x] [Reject missing commitments and signed but incorrect commitments](readiness/validation/scenarios.json) before adopting a block.
- [x] [Recover the winning tip and active stake root](readiness/validation/divergence.json) after competing forks, rollbacks across epoch boundaries and node restarts in private trials.
- [x] Validate commitments [without an additional persistent database](#synchronization-and-storage). Each signed header grows by 34 bytes.

### Production testing

- [x] Replay [30 consecutive mainnet epochs](#encoder-replay-results) with full ledger validation using the fixed-width encoder. Seven complete pairs covered epochs 640 through 669. The eighth enabled pass stopped after its control completed. The [swap-free comparison](#swap-free-mainnet-replay-results) completed six three-way rounds.
- [ ] Sustain a multi-node testnet under realistic network conditions with mainnet-scale UTxOs, transaction loads and script execution.
- [ ] Repeat invalid commitment and recovery tests under that load across epoch transitions, competing forks, rollbacks and restarts. The [three-host trial](#three-host-results) used 10,734,520 mostly dormant UTxOs per node and a single script. Rejection and competing forks ran separately on one host.

### Performance

Each [one-sided 95% upper confidence bound](#analysis-and-reporting) must fall strictly below its limit. Offline replay excludes network synchronization and forging.

- [ ] Keep additional synchronization time below **1%**.
- [ ] Keep additional p99 block forging latency below **1 ms**.
- [ ] Keep additional p99 block validation latency below **1 ms**.
- [ ] Keep additional peak resident memory below **2%**.

### Path to Active

For a future [CIP](https://cips.cardano.org/cip/CIP-0001), agree on the [relationship to CIP-0178](../specification/v1.md#relationship-to-cip-0178), the complete input domain, the era boundary and legacy decoding. Publish the agreed CDDL and vectors. Have independent teams reproduce the bytes and verify distribution selection from ledger state.

Repeat the [integrated comparison](#integrated-node-pilot) on independent operator machines with a separate instrumented control. Repeat the 30-epoch replay and exercise the [full checklist](#acceptance-criteria) on a representative multi-node testnet. Publish failed runs and [confidence bounds](#analysis-and-reporting). Review the codec, block size, API and operator implications with maintainers before proposing any activation.

## Limits of the review evidence

| Record | What was retained | Consequence for review |
| --- | --- | --- |
| [Live three-host network](#live-results) | One planned pair converged. The second control ended on competing tips. Its retry is supplemental. | One complete planned pair cannot establish a latency bound. |
| [Matched relay](#matched-relay-results) | All 504 runs completed. Identical upstream repeats were at least 1 ms slower in 26 of 96 pairs. | Short sequential replays on one guest cannot isolate the cause of the live delays. |
| [Upstream repeatability](#repeatability-results) | Two series of eight pairs with 10,000 measured validations per process. | First memory readings excluded. The second latency bound exceeded 1 ms. |
| [Optimized relay](#optimized-relay-results) | Eight four-way rounds on paired chains. | Peak memory met the target on this workload. Validation p99 and control repeatability missed. |
| [Three-host Plutus trial](#three-host-results) | Both runs finished. We retained a separate interrupted fork test. | One pair with a validation miss in India. No cold sync measurement. |
| [Combined full node](#combined-node-results) | Three nodes with 250,000 initial UTxOs plus separate rejection and fork trials. | Shared host using swap. The full-size genesis files were generated only. |
| [Swap-free relay](#swap-free-relay-results) | All 384 processes completed. The upstream repeat missed in 38/96 pairs. | Small synthetic inputs and unstable tails. |
| [Swap-free replay retry](#swap-free-mainnet-replay-results) | All six rounds with identical block inputs and a separate upstream control. | Two memory misses against upstream. Historical adapter with temporary output in memory. |
| [Swap-free replay interruption](#historical-replay-interruption-and-retry) | A 12.810 s monitoring gap interrupted the first upstream pass. | Exclude the entire first attempt. |
| [Allocation study](#relay-allocation-results) | Kept all 800 runs. System swap counters advanced during 215. | Neither local comparison measures live relay performance. |
| [Revised producer](#live-results-after-preparing-stake) | All 24 live runs completed. The first snapshot setup ended before the write finished. | Four restart pairs completed after waiting for the write. Relay validation still missed the target. |
| [Matched forging](#fixed-body-results) | All 18 layouts in three conditions. Each cold pair saw system swap activity. | The startup comparison cannot establish a latency bound or characterize normal epoch transitions. |
| [Integrated node](#integrated-cold-synchronization) | Six rounds per workload with a source-built upstream control. No guest paging. | Physical isolation is unknown. Simulated links had late writes. Live blocks varied and used synthetic payments. |
| [Cold receivers](#recovery-after-the-japan-route-stalled) | All six UK rounds and the first two Japan rounds. The Japan route stalled during a disabled run. | The incomplete route cannot represent stable synchronization or isolate protocol cost. |
| [Export-free replay](#interrupted-export-comparison) | Seven process summaries. Monitoring lost contact during the eighth run. | The VM expired before archive retrieval. Excluded from qualification. |
| [Full replay](#encoder-replay-results) | Seven complete pairs. The eighth enabled pass was interrupted after its control completed. Every pair recorded host swap reads. | Order is unbalanced. Three pairs missed the memory limit. No swap-free subset exists. |
| [Collector overlap](#partial-results-for-epoch-667) | A reader failure is recorded separately. One full round and one unpaired enabled pass completed after the fix. | Only one comparison. It cannot explain the earlier overruns or establish a memory saving. |

The pilot results come from different code revisions and operating conditions. Earlier controls include substantial memory pressure and timing variation. Retain the original samples and thresholds when assessing new runs. Require a single candidate, representative hardware and independently repeated trials before making production claims. No timing comparison here proves the authenticity of a header supplied to a light client.

## Evidence by build

The [manifest](../review/manifest.json) pins the source revisions for each build. The [implementation guide](../review/implementation.md) explains the changes. Check the [prerequisites](../review/reproduction.md#choose-a-check) before running `python3 scripts/check_review.py --evidence NAME` with a name from the last column. Only `vectors` builds Haskell.

| Claim and workload | Build profile | Finding and limitation | Check |
| --- | --- | --- | --- |
| Next issuer and stake | `v2` | [Two private transitions](#forecasting-the-next-issuer) and 21,444 historical issuer checks. Historical roots are hypothetical. | `v2-election` |
| Praos header checks | `v2` | [Continuous verification](#continuous-praos-verification) across two private boundaries and from the epoch 639 checkpoint. Later forecasts remain conditional. | `v2-praos` |
| Historical transaction proofs | `v2` | [5,570,192 openings and altered IDs](../review/qualification.md#historical-transaction-and-commitment-scan) on hypothetical v2 roots. | `v2-blocks` |
| Historical election reconstruction | `v2` | [30 distributions and 638,103 issuer positions](../review/qualification.md#registration-and-weight-reconstruction) using archived weights. | `v2-history` |
| Compact proofs | `conformance` | Demonstrated on [v1 vectors](../specification/v1.md#cross-language-check). Both languages agreed on 76 requests. | `vectors` |
| Private epoch boundary | `original` | [Both headers](#check-two-headers-without-running-a-node) matched the test anchors. This check does not verify KES signatures or settlement. | `boundary` |
| Roots across 30 mainnet epochs | `cloud-encoder` | [Seven complete pairs](#encoder-replay-results) matched. Median validation p99 rose 0.266 ms. Replay excludes sync and forging. | `replay` |
| Peak memory in that replay | `cloud-encoder` | Threshold missed in three pairs. [Maximum increase](readiness/encoder-replay/bounds.json) was 4.94%. Pair eight was interrupted. | `memory` |
| Epoch 667 collector overlap | `gc-trace` | [Incomplete](#partial-results-for-epoch-667). One round showed +0.16 ms against controls that differed by 0.23 ms. | `collector` |
| Integrated rejection and recovery | `integrated`, `upstream` | [Both invalid headers rejected](#integrated-recovery). Recovered the winning stake in all three small fork tests. | `integrated-recovery` |
| Invalid commitments | `compact`, `precompute` | [Rejected both invalid blocks](readiness/validation/scenarios.json). The second build supplied the negative producer. | `rejection` |
| Fork recovery | `compact` | [Recovered the winning stake root](#cold-synchronization-and-recovery) on small private fixtures. | `recovery` |
| Scheduled production | `validate-compact`, `validate-original` | [Forging p99](#validation-and-forging) rose at most 0.131 ms. Validation missed the limit twice in ten pairs. | `scheduled` |
| Live three-host production | `validate-compact` | [One complete pair](#live-results). UK relay validation p99 rose 21.30 ms. The next control diverged. | `live` |
| Fixed block arrivals | `encoding-new`, `encoding-base` | [One of ten pairs](#linux-encoder-results) exceeded the validation limit. Arrival times came from a recording. | `arrivals` |
| Integrated cold sync | `integrated`, `upstream` | [Six rounds](#integrated-cold-synchronization). Median sync rose 0.115%. One sync miss, one validation miss and three memory misses. | `integrated` |
| Integrated live production | `integrated`, `upstream` | [Six rounds](#integrated-live-production). Median forging p99 rose 1.063 ms. Validation and peak RSS also missed in some rounds. | `integrated-live` |
| Forging on identical bodies | `integrated-forge`, `upstream-forge` | [Cold p99](#fixed-body-results) missed in two of 18 layouts. A preceding block moved the cost earlier. | `forging` |
| Live production after priming | `primed`, `integrated`, `upstream` | [All six forging deltas](#live-results-after-preparing-stake) stayed below 1 ms. Relay validation missed in two and three rounds. | `primed` |
| Matched relay validation | `primed-relay`, `upstream-relay`, `trace-relay` | [Median +0.071 ms](#matched-relay-results). Missed in 30/96 pairs. Identical controls reached +1 ms in 26/96. | `relay` |
| Validation allocation | `lean-relay`, `ranges-relay`, `primed-relay` | [37.3% less extra allocation](#relay-allocation-results) at the median. Validation p99 still rose by at least 1 ms in 28/96 pairs. | `allocation` |
| Swap-free relay | `lean-relay`, `upstream-relay` | [Median +0.235 ms across layouts](#swap-free-relay-results). Upper bound +2.451 ms. Identical controls also missed. | `linux-relay` |
| Swap-free mainnet replay | `lean-replay`, `upstream-replay` | [Median +0.498% replay time](#swap-free-mainnet-replay-results). Validation p99 rose at most 0.933 ms against upstream. Peak memory rose up to 8.431%. | `linux-replay` |
| Mainnet memory review | `lean-replay`, `upstream-replay` | [18 original processes](#investigating-the-memory-misses). Upstream alone varied by 9.316% across six passes. | `original-memory` |
| Heap growth | `lean-replay`, `upstream-replay` | [Six fresh processes](#memory-diagnostic-results). At lower heap growth, peak RSS rose 6.37% against equally tuned upstream. | `memory-trace` |
| Ledger allocation | `lean-replay`, `upstream-replay` | [Epoch 659](#where-memory-rose). A burst in all 24 processes. The original peak times are unknown. | `memory-burst` |
| Replay without per-block exports | `aggregate-replay` | [Incomplete pilot](#interrupted-export-comparison). Two observed pairs changed peak RSS by +7.65% and +0.74%. Arithmetic only. | `interrupted-aggregate` |
| Frozen node recovery | `resume`, `upstream` | [250,000 outputs](#frozen-node-recovery). Both invalid headers rejected. Snapshot catch-up and a 69-block rollback survived restart. | `resume-recovery` |
| Recent snapshot recovery | `resume` | [Five restore points](#recovering-partial-stake-preparation). At 179 blocks, median root derivation fell from 2.325 ms to 0.012 ms. | `preparation` |
| Long upstream control | `upstream-relay` | [First series](#repeatability-results). No latency misses in eight pairs. The launcher contaminated peak RSS. | `calibration-first` |
| Repeated upstream control | `upstream-relay` | [Second series](#repeatability-results). Absolute p99 difference bound 1.077 ms. Corrected memory bound 0.564%. | `calibration` |
| Optimized relay, 10,000 blocks | `lean-relay`, `upstream-relay` | [Median added p99 +0.520 ms](#optimized-relay-results). Upper bound +2.203 ms. Peak RSS bound +0.843%. | `comparison` |
| Three hosts at mainnet UTxO count | `lean`, `upstream` | [All signed commitments matched](#three-host-results). India validation p99 rose 12.446 ms in the only pair. | `sites` |
| India validation timing | `lean`, `upstream` | [568 identical nonempty bodies](#india-relay-latency) in the same pair. The slowdown was concentrated in the first 700 blocks. The cause remains open. | `site-latency` |
| Rollback limit | `lean-relay`, `upstream-relay` | [Eight enabled pairs](#rollback-limit-results) stayed below 1 ms added p99. Moving the limit moved immutable copies. The live miss remains unexplained. | `window` |
| Full node with Plutus | `lean`, `upstream` | [1,026 matching blocks](#combined-node-results), relay restart and a separate 68-block stake rollback. Local functional tests only. | `candidate` |
| Previous snapshot | `primed`, `integrated` | [Four restart pairs](#recovery-after-preparing-stake) restored the same tip and stake. One snapshot source. | `primed-restore` |
| Rejection and branch recovery | `primed`, `upstream` | [Both invalid inputs rejected](#recovery-after-preparing-stake). All three small stake-changing forks recovered. | `primed-recovery` |
| Cold sync over two routes | `encoding-new` | [Threshold missed](#results-by-receiver) in three of six UK pairs. Japan completed two of six. | `receivers` |

The three-host comparison used a single synthetic script. No result above establishes all the required bounds on one implementation under sustained production conditions.

## Forecasting the next issuer

The [v2 node](../devnet/v2/Commitment.hs) and [Python implementation](../scripts/election.py) agreed on all 130 signed headers in a [private Conway trial](readiness/v2/summary.json). One producer and a validating relay ran on one Mac with three registered pools. With 300 slots per epoch and 80 ms slots this checks correctness only. Every header added 34 bytes. The [native checker](../devnet/lifecycle/Main.hs) restored each predecessor from serialized ledger state with its UTxO tables reattached. Both application and reapplication matched fresh derivation for all 130 blocks before and after restoration.

A transfer of 100 ADA at slot 16 increased the stake of a delegated account. The header at slot 307 still committed to the original active weight. Its forecast authenticated the new weight and VRF key hash for the issuer of the first block in epoch 2 at slot 614. The issuer’s share changed from `7/20` to `2520001/7200001`. The relay restored a snapshot between the anchors. A separate validator rejected both a stock header and a signed block whose producer changed only the forecast digest. Neither chain was adopted.

The [checker](../readiness/election_trial.py) reconstructs the first two distributions from public genesis balances and the transfer. It checks them against the restored relay’s go and set snapshots. The new mark also includes rewards. The checker takes that later forecast from the relay’s snapshot. An initial development run timed out before forging. Another run exposed an incorrect assumption in the checker that the transfer determined the entire later mark. The published run uses a distinct network magic and the corrected checker.

### Historical issuer check

The [snapshot reader](../readiness/election_snapshot.py) used the final ledger state of mainnet epoch 639 at slot `191116786`. The set snapshot matched all 2,873 active weights, fractions and VRF key hashes. The mark contained 2,875 pools. Its weights reproduced the [epoch 640 replay’s v1 root](readiness/0-on.csv). Both distributions included 152 pools with zero stake.

Using the preceding block’s transaction IDs and these two distributions, we calculated a **hypothetical v2 root**. All 21,444 headers in epoch 640 linked to the previous hash through the recorded tip. For all 964 distinct issuers, every header’s cold key and VRF key matched a forecast entry with positive weight. All 5,748 current and forecast pool openings verified. Binary proofs used 281–473 bytes for current stake and 313–473 bytes for forecast stake, including the opposite distribution and transaction digests. These sizes exclude the claim, authenticated header and JSON encoding.

Mainnet never signed this root. The archive includes the original headers and extracted pool records. Extracting again from the original checkpoint checks the source hash and snapshot fields. Checking the archive alone assumes those records. No pool present in both snapshots changed VRF hash. Key rotation has only synthetic test coverage. This check does not verify VRF proofs, KES, operational certificates, settlement or the validity of ledger transitions. [Reproduction instructions](../review/reproduction.md#verify-v2) cover both checks.

## Continuous Praos verification

The [standalone client](../scripts/praos.py) checks 129 successors to a private checkpoint across two epoch transitions. The second transition depends on ledger-valid forecasts. The [historical replay](../review/praos.md#recovering-the-historical-starting-state) recovers 3,391 starting counters and computes the epoch 640 and 641 nonces. All 21,444 original headers passed Praos checks against the reconstructed stake view. Mainnet did not sign that view.

The [three-pass measurements](../review/praos.md#measurements) give median historical p50 of 713 µs and p95 of 1,110 µs. Peak traced Python allocation was 609,538 bytes. The projected v2 payload is 28,870,872 bytes per epoch at this header count. These are client measurements, separate from full-node performance. [Signed sibling tests](../review/praos.md#rejection-and-fork-tests) establish why eligibility checks alone cannot settle a chain.

## Performance and coverage figures

![Changes in synchronization time, forging and validation p99, and peak memory across individual pairs](figures/performance.svg)

The panels use different workloads and scales. Pair labels start at 1 in execution order. Negative values mean a lower measurement with commitments enabled. The [analysis plan](#analysis-and-reporting) explains why the exploratory samples cannot support production confidence intervals.

![Build profiles and measured outcomes by workload, including missing production evidence](figures/coverage.svg)

[Regenerate the figures](../scripts/review_figures.py) with `python3 scripts/review_figures.py`. The integrated and primed performance rows compare enabled with upstream. The replay validation column uses p99 across the full window. [Three individual epoch comparisons](#garbage-collection-in-epoch-667) missed the limit. The [fixed-arrival trial](#linux-encoder-results) uses recorded blocks and omits live synchronization.

## Research history

These tables summarize individual experiments in their original contexts. A result applies to the build and workload described in the linked record.

### Mainnet replay and proof costs

| Experiment | Finding |
| --- | --- |
| [Three commitments, 1,024 blocks](summary.json) | UTxO updates took 4.78 of the 4.87 seconds spent on commitments. |
| [Four UTxO indexes](updates/summary.json) | All roots matched. Packed updates were 27% faster in isolation. Disk storage cut initial heap use from 756 to 52 MB. |
| [Incremental compaction](storage/summary.json) | The slowest update fell from 7.19 s to 292 ms, but p99 rose from 12.52 to 22.64 ms. |
| [Transactions and stake, 51,770 blocks](pair/summary.json) | Both roots took 2.55 s alongside 326.47 s of ledger work. Median proofs were 456 bytes per transaction and 441 per pool. |
| [30 epochs on a Mac](readiness/summary.json) | Haskell and Python matched all 638,103 roots. Replay took 77.86% longer under heavy swapping. |
| [Computing only the root](readiness/root-cost.csv) | On decoded inputs, skipping proof construction cut runtime from 6.52 to 4.66 s and allocation from 20.11 to 10.77 GB. |
| [Epochs 640 to 669 on Linux](readiness/linux/summary.json) | Optimized replay took 0.20% and 0.45% longer. Validation p99 rose about 0.16 ms in both runs. |
| [Fixed-width encoder, 30 epochs](#encoder-replay-results) | Median replay time rose 0.19% and validation p99 rose 0.266 ms. Peak memory rose by up to 4.94%. Epoch 667 exceeded the validation limit in three pairs. |
| [Garbage collection in epoch 667](#garbage-collection-in-epoch-667) | All three p99 overruns persisted after excluding blocks that recorded a major collection. Excluding the next 250 blocks too reduced those differences to 0.11–0.41 ms. The original misses still count. |
| [Two controls in epoch 667](#partial-results-for-epoch-667) | One of six planned rounds completed. Validation p99 rose 0.16 ms against the control average and 0.22 ms after excluding concurrent collection. Peak memory varied by 2.41% between identical controls. |

### Signed headers and recovery

| Experiment | Finding |
| --- | --- |
| [Invalid headers](devnet/scenarios.json) | Validators rejected both a missing root and a signed but incorrect root. |
| [Forks with different stake](readiness/network/divergence.json) | Nodes recovered the winning tip and stake root after rollbacks of 63, 54 and 66 blocks and subsequent restarts. |
| [One producer and two relays](readiness/network/network.json) | All 2,052 commitments matched. One relay’s validation p99 rose 1.08 ms. |
| [Seven nodes in three countries](readiness/wan/summary.json) | All 1,533 commitments matched. Cold sync took 3.48% and 3.91% longer. |
| [Preparing stake in advance](readiness/isolation/summary.json) | The root was ready at all six epoch transitions. Forging p99 rose at most 0.151 ms. |
| [Linux without swap or extra tracing](readiness/linux-plain/summary.json) | Validation p99 still rose by up to 4.72 ms and peak memory by up to 6.66%. |
| [Compact stake cache](readiness/compact/comparison.json) | Median peak memory overhead fell from 2.52% to 1.35%. All 72 fresh peers recovered the expected tip and stake root. |
| [Fixed block schedule](readiness/validation/summary.json) | With the compact cache, validation p99 rose 0.74 ms at the median. Two of ten pairs exceeded 1 ms. |

### Longer synchronization and fork trials

| Experiment | Finding |
| --- | --- |
| [8,194 blocks on simulated links](readiness/long-sync/summary.json) | Median sync time rose 1.63% and 0.62%. Averaging repeated controls reversed which link met the target. |
| [Separate Linux cores](readiness/linux-sync/summary.json) | Median increases were 0.05% and 0.76%. Four of twelve pairs exceeded 1%. |
| [Same chains across three hosts](readiness/wan-long-sync/summary.json) | Traffic rose 0.70%. Median sync time changed by −0.03% in the UK and +5.76% in Japan. One peer needed a retry. |
| [Live three-host network](readiness/wan-long/summary.json) | Forging met the limit in the only complete pair. UK relay validation p99 rose 21.30 ms and observer memory rose up to 7.96%. The second control ended on competing tips. |
| [Six-node fork analysis](readiness/fork-latency/summary.json) | Switches occurred in 8.8% of slow validations and 9.1% overall. The UK delay remains unexplained. |
| [36 Linux replays with fixed arrivals](readiness/fork-replay/summary.json) | All 4,680 switches were correct. With fewer timing markers, validation thread allocation rose 3.27%. Two of six pairs exceeded the 1 ms p99 limit. |
| [Fixed-width encoding](readiness/encoding/summary.json) | Allocation per stake root fell 64%. Extra allocation on the validation thread fell from 3.27% to 1.81%. All 50 replays recorded host swap activity. |
| [Linux encoder without swap](readiness/encoding-linux/summary.json) | Peak memory rose at most 1.22%. Extra p99 validation time was 0.153 ms at the median and 1.266 ms at worst. Total fork replay time rose 2.23%. |
| [Header reuse](#reusing-the-signed-header) | All 2,312 blocks reconstructed byte for byte. Reusing headers could reduce traffic overhead from 0.70% to 0.38% in the model. Live timing is untested. |
| [Repeated controls](#synchronization-variability) | Identical controls differed by at least 1% in 19 of 36 comparisons. Choosing the other control changed the verdict in ten. |
| [Block arrival and validation](#results-by-receiver) | UK median sync changed by −0.38%. Validation p99 rose by up to 3.17 ms and peak RSS by 2.99%. Japan completed two of six rounds. Waiting for requested blocks accounted for 10.06 s of a 10.37 s slowdown in one round. |

## Experiment index

| Experiment | Instructions |
| --- | --- |
| [Original three-subtree format](#original-three-subtree-format) | [Encoding](#what-the-root-means) |
| [First mainnet replay](#first-mainnet-replay) | [Reproduce](#replay-and-check) |
| [UTxO index updates](#utxo-index-updates) | [Reproduce](#compare-utxo-indexes) |
| [UTxO compaction and recovery](#utxo-compaction-and-recovery) | [Reproduce](#replay-with-compaction-and-recovery) |
| [Transaction and stake proofs](#transaction-and-stake-proofs) | [Reproduce](#transaction-and-stake-comparison) |
| [Mainnet fixtures and replay commands](#mainnet-fixtures-and-replay-commands) | [Verify an example](#check-the-published-proof) |
| [Signed headers on a private network](#signed-headers-on-a-private-network) | [Reproduce](#reproduce) |
| [Thirty mainnet epochs and local relays](#thirty-mainnet-epochs-and-local-relays) | [Mainnet replay](#reproduce-the-replay) or [private network](#reproduce-the-private-network) |
| [Optimized Linux replay](#optimized-linux-replay) | [Reproduce](#reproduce-the-pilot) |
| [Three-host pilot](#three-host-pilot) | [Reproduce](#reproduce-the-three-host-pilot) |
| [Preparing the next stake root](#preparing-the-next-stake-root) | [Reproduce](#reproduce-stake-preparation) |
| [Stake preparation on Linux](#stake-preparation-on-linux) | [Reproduce](#repeat-the-comparison-without-swap) |
| [Fixed block schedule and compact cache](#fixed-block-schedule-and-compact-cache) | [Reproduce](#reproduce-the-fixed-schedule) |
| [Longer chains on simulated links](#longer-chains-on-simulated-links) | [Reproduce](#reproduce-the-longer-chains) |
| [Synchronization on separate Linux cores](#synchronization-on-separate-linux-cores) | [Reproduce](#reproduce-the-linux-synchronization-trial) |
| [Longer trials across three hosts](#longer-trials-across-three-hosts) | [Reproduce](#reproduce-the-longer-three-host-trial) |
| [Validation during competing forks](#validation-during-competing-forks) | [Reproduce](#reproduce-the-six-node-trial) |
| [Replaying fixed arrivals on Linux](#replaying-fixed-arrivals-on-linux) | [Reproduce](#reproduce-the-fork-replay) |
| [Allocation comparison](#allocation-comparison-design) | [Reproduce the encoder comparison](#reproduce-the-encoder-comparison) |
| [Reusing the signed header](#reusing-the-signed-header) | [Check the transport model](#check-the-transport-model) |
| [Synchronization variability](#synchronization-variability) | [Recompute the control comparisons](#check-the-transport-model) |
| [Linux encoder and network timing pilot](#linux-encoder-and-network-timing-pilot) | [Check the Linux records](#linux-encoder-results) |
| [Block arrival and validation](#results-by-receiver) | [Check the three-host traces](#reproduce-the-fetch-measurements) |
| [Fixed-width encoder, 30 mainnet epochs](#encoder-replay-results) | [Reproduce](#reproduce-the-eight-pairs) |
| [Two controls and the encoder in epoch 667](#matched-replays-of-epoch-667) | [Reproduce](#repeat-the-matched-replays) |
| [Integrated node pilot](#integrated-node-pilot) | [Reproduce the three-way comparison](#reproduce-the-integrated-pilot) |
| [Forging latency investigation](#forging-latency-investigation) | [Reproduce the matched schedules](#reproduce-the-forging-investigation) |
| [Preparing the active stake root](#preparing-the-active-stake-root) | [Repeat live forging and snapshot recovery](#reproduce-the-live-comparison) |
| [Matched relay validation](#relay-validation-with-matched-blocks) | [Replay signed blocks or generate fresh inputs](#reproduce-the-relay-comparison) |
| [Reducing allocation during validation](#reducing-allocation-during-validation) | [Replay signed chains and decoded mainnet inputs](#reproduce-the-allocation-comparison) |
| [Swap-free Linux qualification](#swap-free-linux-qualification) | [Check the host](#check-the-linux-environment) and [repeat both comparisons](#reproduce-the-linux-comparisons) |
| [Upstream relay repeatability](#upstream-relay-repeatability) | [Run the long control pairs](#reproduce-the-repeatability-test) |
| [Optimized relay comparison](#optimized-relay-results) | [Run all four configurations](#reproduce-the-optimized-relay-comparison) |
| [Combined node with Plutus and recovery](#combined-node-results) | [Run the live and fork tests](#reproduce-the-combined-node-trial) |
| [Three-host Plutus trial](#three-host-results) | [Run both arms and the fault tests](#reproduce-the-three-host-trial) |

## Original three-subtree format

A light client asks how much active stake a pool had at a particular block. A Merkle path answers that question only if the client already trusts the root. In this experiment a local replay supplies the reference root. No current Cardano rule, signature or header authenticates it.

### What the root means

Use the block’s original transaction order, the UTxO set after the block and the active Praos distribution for its epoch. The first block in a new epoch includes the epoch transition and that block’s transactions. The stake tree can be reused within an epoch. The block commitment still changes with the slot.

Let `H` be BLAKE2b with a 32-byte output. All tags are single bytes written in hexadecimal. Integers use unsigned 64-bit big-endian encoding unless specified otherwise. Concatenation is written `||`. Hash bytes and identifiers are raw bytes.

```text
H(00 || ASCII("cardano-commitments/v0") || network_magic || slot || epoch
     || transactions || utxo || stake)
```

A single inclusion proof requires the two other 32-byte roots in addition to its local path. A verifier must use the network, slot, epoch and root from the authenticated context. The example file contains all three proofs for convenience. A compact binary transport and the Cardano header encoding remain open.

### Transaction IDs and pool weights

Pair adjacent nodes from left to right. Carry an odd final node up unchanged. The top of an empty tree is an empty byte string. Index from zero.

| Field | Transaction IDs | Active stake |
| --- | --- | --- |
| Row order | Block body order | Ascending raw pool ID |
| Row value | 32-byte transaction ID | 28-byte pool ID followed by stake in lovelace |
| Leaf | `H(01 ‖ index ‖ value)` | `H(04 ‖ index ‖ value)` |
| Parent | `H(02 ‖ left ‖ right)` | `H(05 ‖ left ‖ right)` |
| Root | `H(03 ‖ count ‖ zero ‖ top)` | `H(06 ‖ count ‖ total ‖ top)` |

The denominator is the ledger’s total active stake in lovelace. The prototype requires a positive total, unique ordered pool IDs and exact agreement between the sum of the weights and that total. The pinned ledger exposes the active distribution as `nesPd`. The newer adapter reads `nesStakePoolDistrG`. A transaction inclusion claim covers the ID even if phase-two validation failed. It says nothing about execution success or witnesses.

The path is the leaf tag, count, total (zero for transactions), index and bottom-up siblings. A promoted odd node consumes no sibling. A verifier checks the claimed ordinal and total, derives the orientation at each level and rejects missing or trailing bytes.

### Unspent outputs

A key is the previous 32-byte transaction ID followed by its unsigned 16-bit big-endian output index. A record is `key || H(07 || output)`. The output uses the pinned Conway ledger’s `MemPack` encoding. This is a storage format. A CIP needs stable, independently implementable value encodings and rules for era transitions.

Route on the first 18 bits of the key, most significant bit first. A zero goes left. For each bucket concatenate its 66-byte records in ascending key order. The bucket hash is `H(08 || records)`, including `H(08)` for an empty bucket. Each parent is `H(09 || left || right)`. The UTxO root is the top parent. The optional export concatenates records in key order. It contains no output bodies, tree nodes, framing or history.

A path contains 18 sibling digests from the bucket upwards, followed by the entire bucket. The claimed key and output are separate. Check membership of the exact record on a record boundary and recompute the path. Bucket sizes depend on the workload. Outputs from one transaction share the same prefix. The measured maximum is not a protocol bound.

### Limits of the experiment

This is an offline cost model for one Conway window. Rewards, governance, registrations, VRF keys, epoch nonces and protocol parameters are outside the committed data. In particular the stake claim alone cannot authenticate a future Praos header. The prototype assumes a separately authenticated header chain with a chain selection and settlement policy.

A deployed design would need a consensus rule requiring nodes to recompute the root and reject mismatches. It would have to define which earlier authenticated information lets a client validate a new epoch’s header before relying on the root in that header. It would also need a stable ledger encoding, hard fork rules, resource bounds, rollback retention and proof availability. An operator could compute these roots today, but a client would still need an independent trust anchor.

[Back to the experiment index](#experiment-index)

## First mainnet replay

A light client could check the sample pool’s weight with a 473-byte path to a trusted root. The expensive part for the node was maintaining the UTxO tree. It accounted for 98.2% of the measured commitment time. A [follow-up experiment](#utxo-index-updates) compares faster in-memory updates and two ways of storing UTxO buckets on disk.

The [experimental ledger package](https://github.com/jtranq/cardano-ledger/tree/4df1acf4d21a5e6cea92176bdcd04521ef3c4cfb/experimental/commitments) computes the three roots. The [consensus adapter](https://github.com/jtranq/ouroboros-consensus/tree/001bd30eded9f3736a7cf61659145612ff680ac4) measures them in `db-analyser`. For the published mainnet replay we used the [release-compatible adapter](https://github.com/jtranq/ouroboros-consensus/tree/99d6c1cea40313237b0c44112fdc46fb60d07b2d) to read the node 11.2.4 snapshot.

### Block processing

The analyser validated 1,024 consecutive Conway blocks, 512 on each side of the transition from epoch 674 to 675. They contained 4,887 transactions and 30,987 net UTxO changes. The first block was at slot `206226644`. The last was at `206246905`.

| Combined run | Median per block | p95 | At the epoch boundary | Total |
| --- | ---: | ---: | ---: | ---: |
| Transaction IDs | 0.012 ms | 0.035 ms | 0.035 ms | 0.015 s |
| Active stake and epoch lookup | 0.032 ms | 0.077 ms | 24.182 ms | 0.061 s |
| UTxO changes | 1.862 ms | 18.211 ms | 49.407 ms | 4.782 s |
| Top root and cache update | 0.009 ms | 0.018 ms | 0.092 ms | 0.010 s |
| All commitment work | 1.919 ms | 18.298 ms | 73.716 ms | 4.868 s |

The combined run spent 21.02 seconds in the existing ledger timer and another 4.87 seconds in the commitment hook. The hook alone took 23.2% as long as the ledger work in that process. The slowest update was 80.42 ms. The stake tree was rebuilt once at the boundary after its initial construction.

### Operator cost

| Process | Ledger timer | Whole process | Peak macOS footprint | Peak RSS | Cumulative heap allocations |
| --- | ---: | ---: | ---: | ---: | ---: |
| Baseline | 10.71 s | 94.72 s | 10.25 GB | 3.53 GB | 120.54 GB |
| Combined | 21.02 s | 151.86 s | 16.41 GB | 4.61 GB | 148.62 GB |
| Audit | 38.45 s | 402.18 s | 24.66 GB | 3.39 GB | 187.72 GB |

The combined process took 57.14 seconds longer and its peak footprint was 6.16 GB higher. Building the initial UTxO index took 37.03 seconds. Wall time also includes loading the checkpoint, advancing to the window and shutting down. The audit additionally recomputed stake every block, exported the index and performed a second full scan.

These are single observations on a 16 GB Apple M5 running macOS 26.4, GHC 9.6.7 and consensus 5.5. The machine swapped and other work ran concurrently. RSS measures resident memory and can understate demand under pressure. Cumulative allocations include memory reused by the garbage collector. The ledger timer itself nearly doubled between the baseline and combined runs. The direct hook timing misses those indirect effects. These measurements cannot establish a steady-state sync penalty or a production RAM requirement.

The audit and combined runs produced identical roots throughout the window. During the audit the hook median was 4.51 ms and p95 was 38.88 ms. Use the combined run for the first estimate of ordinary operation.

### What was checked

The independent Python implementation recomputed all 1,024 transaction roots from the original block CBOR. It reconstructed both stake roots from the starting checkpoint. Epoch 674 had 2,809 pools with active stake. At slot `206236815` the count became 2,807. All block roots recombined correctly. Stake stayed constant on each side of the boundary.

The final UTxO set had 10,734,520 entries. The incremental root matched a fresh scan of the ledger tables. Rebuilding from the exported index also gave the same root. The Haskell tests cover updates, rollback and replay, invalid membership paths and a shared Python vector. The sample block reapplication timer returned zero. It cannot establish a rollback cost. This run did not measure fork switching or the cost of keeping rollback history.

### Index and proof costs

The flat index takes 66 bytes per live output. The final export used 708,478,320 bytes. That is one current index, with no history or output bodies. The audit run took 36.72 seconds to export it and 132.43 seconds to rebuild the root from the final tables. On the older downloaded checkpoint a [standalone run](index.json) measured 756 MB of live heap after collection and 2.01 GB peak footprint for the index builder. Those measurements exclude the node.

| Claim at slot `206246905` | Local path | Path with two other roots | Median Python verification |
| --- | ---: | ---: | ---: |
| Transaction ID | 217 B | 281 B | 8.33 µs |
| Unspent output | 3,216 B | 3,280 B | 19.92 µs |
| Pool weight | 409 B | 473 B | 12.92 µs |

Sizes exclude the claimed data, block context and transport framing. These are three individual examples. The [verification benchmark](verification.json) checks the same decoded claim 10,000 times and recomputes the top root. Its timer excludes JSON decoding and header authentication.

On the downloaded snapshot, the median output path was 3,282 bytes at depth 18. At depth 22 it would be 968 bytes. The [bucket analysis](buckets.json) weights each output equally. Increasing depth also means more branches to store. It does not bound worst-case bucket sizes. All outputs from one transaction share a prefix.

### Scope

The [measurements and compressed traces](./) and [reproduction steps](#mainnet-fixtures-and-replay-commands) cover one short mainnet window. The newer consensus branch was build-checked only. Before considering a consensus rule, repeat over full epochs on dedicated hardware, test chain switches, measure persistent storage and sync, and define portable output encodings and authenticated header bootstrap. No mainnet header authenticates the [example proof](example.json).

[Back to the experiment index](#experiment-index)

## UTxO index updates

A block that spends one output changes one leaf bucket. The [first implementation](#first-mainnet-replay) unpacked every record in that bucket into a map and then packed them all again. An average bucket in this snapshot holds about 41 records. The [new implementation](https://github.com/jtranq/cardano-ledger/tree/a375d8923e56546cf3e84c4f1dc19b35272509fd/experimental/commitments) binary searches the sorted records for each edit and copies the untouched spans. It also keeps the branch digests in compact byte strings while hashing.

**Use packed updates when memory is available.** They reduced isolated update time by 27% and cumulative allocations by 50%. **Investigate buffered disk storage for smaller machines.** It needs much less heap and produced exactly the same commitments. The scratch file still grows without bound.

### Isolated update cost

The [release adapter](https://github.com/jtranq/ouroboros-consensus/tree/136c1d6a1373d41c01db97896c536a61914b2cee) captured the ledger's net changes for 13,535 mainnet blocks. Starting from 10,741,092 outputs at slot `205977556`, each implementation applied the first 12,511 blocks. We then timed 1,024 blocks spanning the transition to epoch 675. The measured window contained 13,268 additions and 17,719 deletions.

Each row below is the median of five passes from the same immutable starting root. The total includes the final flush. The per-block percentiles measure updates alone. The heap column measures live Haskell data after loading the starting snapshot and collecting garbage, before reading the trace. MB uses decimal units.

| Standalone index | Time for 1,024 blocks | p50 per block | p95 per block | Initial heap | Allocated per pass | File growth per pass |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Original map updates | 405.7 ms | 229 µs | 1,447 µs | 756 MB | 1,012 MB | 0 |
| Packed updates in memory | 295.8 ms | 166 µs | 926 µs | 762 MB | 510 MB | 0 |
| Packed updates on disk | 577.2 ms | 308 µs | 1,795 µs | 52 MB | 634 MB | 46.4 MB |
| Buffered writes to disk | 454.5 ms | 225 µs | 1,422 µs | 52 MB | 635 MB | 24.8 MB |

Allocations are cumulative. The standalone process peaked at 2.32 GB for the original index, 2.37 GB for the packed index and 334 MB for each disk variant. The OS can use additional memory to cache disk pages. These figures exclude the node's ledger and validation work.

### Replay with the ledger

We ran the packed in-memory version through `db-analyser` with full ledger validation. Every transaction, stake, UTxO and combined root matched the audit. The final index contained 10,734,520 outputs. The [new trace](updates/combined.roots.csv.gz) records wall-clock time inside each component, including extracting and encoding the ledger changes. The [ledger timer](updates/combined.csv.gz) stops before the commitment code.

| Metric | Original | Packed |
| --- | ---: | ---: |
| UTxO time over 1,024 blocks | 4.78 s | 3.56 s |
| Median UTxO time per block | 1.86 ms | 1.52 ms |
| p95 UTxO time per block | 18.21 ms | 13.81 ms |
| All commitment work in the window | 4.87 s | 3.63 s |
| Ledger timer | 21.02 s | 20.56 s |
| Initial index build | 37.03 s | 40.53 s |
| Whole process | 151.86 s | 151.16 s |
| Peak macOS footprint | 16.41 GB | 15.77 GB |

The measured UTxO time fell by 26%. The whole process spent most of its time loading and advancing the checkpoint and building the index. These were separate single runs under memory pressure with swapping and other processes active. The small difference in total runtime is inconclusive. Neither run measured network synchronization.

### Why buffering helps

The disk versions keep branch hashes and file offsets in memory. Each bucket read is checked against its cached digest. Appending a new version preserves the old one for rollback. Direct mode writes every changed bucket after each block.

There were 16,058 bucket updates but only 10,308 distinct buckets. Buffered mode computed every intermediate root and held the new bucket contents in memory. At the end of the window it compared the old and new trees by hash. It skipped unchanged subtrees, including buckets that returned to their initial contents. Keeping both the starting and unflushed ending versions live used 88 MB of heap in an extra untimed pass. Flushing took 39 to 67 ms. Deferring writes saved 47% of file growth. A synchronous flush can delay the next block.

Both disk modes wrote a 709 MB initial file. Advancing to the measurement window using direct writes grew it to 1.23 GB. The buffered run batches only the measured window. File growth counts appended bytes, excluding filesystem overhead. Flush drains the application buffer. It does not guarantee persistence through a crash.

These are temporary files. A production design would need to reclaim obsolete versions while keeping any buckets still needed for rollback. It would also need a way to restore or rebuild the offsets after restart. The [follow-up replay](#utxo-compaction-and-recovery) tests byte-triggered checkpoints, incremental compaction and restart on a longer mainnet window.

### Correctness and scope

All 20,480 per-block UTxO roots matched the original [audited trace](audit.roots.csv.gz). That audit compared the final root with a fresh scan of the ledger tables. The [format](#original-three-subtree-format), proof sizes and authentication assumptions are unchanged. The tests cover conflicting edits in one bucket, rollback, proofs before and after flushing, cancelled writes and corrupted bucket data. The disk variants run in the standalone benchmark only. Cardano nodes and headers are unchanged.

The [raw timings](updates/timings-ns.csv.gz) give nanoseconds per slot and pass. The [report](updates/summary.json) includes each pass, allocation counts, file sizes and memory measurements. See the [reproduction steps](#compare-utxo-indexes).

This was one short window on a 16 GB Apple M5 running macOS 26.4. The same trace and checkpoint were reused. The first buffered pass took 689 ms including the flush. Subsequent passes took 445 to 471 ms. The OS cache was left enabled. A cold start on slower storage could cost more. This experiment cannot establish an annual storage budget or an end-to-end sync penalty.

[Back to the experiment index](#experiment-index)

## UTxO compaction and recovery

A node that appends every updated bucket eventually spends most of its disk space on spent outputs and obsolete copies. Rewriting the whole live set at once delayed a single block by over seven seconds. Spreading the copy over 512 blocks reduced the longest measured commitment update to **292 ms**. The cost moved into those 512 blocks. The 95th percentile over the whole run nearly doubled.

Incremental compaction is the better starting point for further research. The current design still pauses block processing to publish checkpoints. The next experiment should move copying and publication off the block-processing thread and measure how far a bounded queue falls behind during a busy replay. The results here do not justify making the commitment mandatory.

### Latency and resource costs

The same 13,535 mainnet blocks were validated three times. Times below measure the incremental work of maintaining all three commitments and their combined root. Each long run with commitments published 18 checkpoints after the initial one.

| Measurement | Synchronous compaction | Incremental compaction |
| --- | ---: | ---: |
| Median commitment work per block | 0.915 ms | 0.967 ms |
| p95 | 5.52 ms | 10.30 ms |
| p99 | 12.52 ms | 22.64 ms |
| Longest block update | 7,191 ms | 292 ms |
| Median over the 512 blocks after the first trigger | 1.03 ms | 14.61 ms |
| p95 over those 512 blocks | 4.82 ms | 31.91 ms |
| Final checkpoint outside the last block | 7,427 ms | 86 ms |
| Commitment work including final flush | 39.53 s | 33.16 s |
| Active file at the end | 708 MB | 848 MB |
| Retained files at the end | 1,563 MB | 854 MB |
| Peak file space during the forward run | 1,583 MB | 1,599 MB |
| Index writes after initial build | 1,754 MB | 1,045 MB |

At slot `206107121` the synchronous checkpoint took 7.17 seconds. The incremental checkpoint took 265 ms. Copying over the following 512 blocks raised their total commitment time from 0.84 to 8.77 seconds. The incremental writer finished reconciling the new file at slot `206124726`. That checkpoint took 139 ms.

**The runs ended at different stages of compaction.** The synchronous writer completed a second copy at shutdown. The incremental writer crossed the threshold again at that same final checkpoint and had no further blocks to drive the second copy. The difference in bytes written and total commitment time therefore includes deferred work. It cannot establish a sustained write reduction. Decimal MB and GB are used for measurements.

| Whole analyser process | Disabled | Synchronous | Incremental |
| --- | ---: | ---: | ---: |
| Ledger timer | 78.64 s | 96.77 s | 100.58 s |
| Initial index build | N/A | 32.82 s | 34.34 s |
| Elapsed | 134.79 s | 247.69 s | 244.07 s |
| Peak macOS footprint | 10.09 GB | 15.08 GB | 15.39 GB |
| Peak resident memory | 4.54 GB | 3.03 GB | 4.32 GB |

Do not use the earlier 52 MB standalone heap figure to estimate additional node RAM. These process measurements include the entire in-memory ledger. Swapping can push resident memory down while total memory demand rises.

### Restart and rollback

Both fresh processes reproduced all 317 remaining blocks from the previous checkpoint, including the transaction, stake, UTxO and combined roots. The index took 6.86 seconds to recover in the synchronous run and 5.42 seconds in the incremental run. The whole processes took 100.13 and 81.48 seconds respectively. They had to reconstruct Cardano ledger state separately from an older snapshot.

The synchronous restart briefly needed **2.28 GB** of index files. The new file had to be written before either of two existing versions could be retired. The incremental restart peaked at 866 MB and ended before the next copy took place. Leave space for a third data file when planning a rollback.


### Workload and comparison

The analyser validated 13,535 mainnet blocks from slot `205977601` to `206246905` across the transition from epoch 674 to 675. These blocks made 322,776 net UTxO changes. The initial snapshot held 10,741,092 outputs. The final index held 10,734,520. All modes used the same in-memory ledger configuration. The control disabled commitments. Both other runs computed the transaction, active stake, UTxO and combined roots at every block.

The [earlier comparison](#utxo-index-updates) measured the index on its own. In this experiment the analyser keeps the full ledger in memory. Timing includes validation, garbage collection and input encoding. The process timer also includes loading the snapshot, constructing the index, writing results and shutting down. The hook timer covers only the added work on each block. It includes any checkpoint made on that block. The last short interval is flushed at shutdown and included once in the reported total.

These are single runs on a 16 GB Apple M5 running macOS 26.4 with GHC 9.6.7. The machine swapped. Other local tasks ran concurrently, including some build work during the control and restart testing. A few seconds of difference between runs is inconclusive. Disk usage is the logical size of index files. Writes are application bytes for bucket data and manifests. Neither measures physical SSD writes, page cache or filesystem overhead.

### When a checkpoint becomes usable

The offline adapter writes a checkpoint after 1,024 blocks or 32 MiB of staged bucket data. A block is always finished first. Repeated edits count toward that threshold even when they later cancel. Each checkpoint has a 3,145,853-byte manifest containing the network, slot, block hash, UTxO root and bucket locations. The writer syncs the data before replacing the older of two manifests. The hash of a manifest detects corruption. It does not authenticate a chain point.

The synchronous version copies the live records into a new file when obsolete records exceed 128 MiB. The incremental version starts a copy at that threshold. Each subsequent block copies one range of 512 buckets out of 262,144. A later checkpoint reconciles changes since the copy started before switching files. The threshold triggers work. Both disk usage and pending data can exceed their thresholds. Prefix ranges contain different amounts of data.

Only files still needed for a published checkpoint or an ongoing copy are retained after a successful checkpoint. Up to three data files can coexist during a switch. A rollback beyond the two retained checkpoints needs a ledger rebuild. No historical proofs are archived by this experiment.

### Verification

An [independent Python implementation](../scripts/check_roots.py) read the packed snapshot and recomputed UTxO commitments from the pinned ledger changes. This checks the index algorithm. It relies on the analyser for ledger transitions. The last 1,024 blocks were also compared against the [original audit](#first-mainnet-replay), which rebuilt the final index from the ledger tables.

A fresh analyser process selected the previous published checkpoint at slot `206240345`. It checked the network, slot and header hash against the ledger. It rehashed the live records and compared the result to the expected root from the first run. This simulates a known root. Cardano headers do not currently authenticate that value.

The tests include a child process that exits abruptly after writing uncommitted data. They also cover wrong fork and network identities, torn manifests, corrupt buckets, cancelled edits, switching to an older checkpoint and updates while a copy is underway. Power loss, disk exhaustion, deep chain reorganizations and live block production remain untested.

Both strategies matched all 13,535 independently recomputed UTxO roots and all four audited roots at each of the last 1,024 blocks. Every checkpoint agreed on the block hash and root. These are offline research commitments. They have no effect on Cardano validation or chain selection.

The [measurements](storage/summary.json), [raw traces](storage/) and [reproduction instructions](#replay-with-compaction-and-recovery) cover the full comparison. The [ledger fork](https://github.com/jtranq/cardano-ledger/tree/3ef3f4cdfd0f52208d2363b839cd540194f9f859/experimental/commitments) implements the index. The [release adapter](https://github.com/jtranq/ouroboros-consensus/tree/0f2f84b03d215f72a69bce1e6c2a31d957f57e72) supports this snapshot. The [newer consensus adapter](https://github.com/jtranq/ouroboros-consensus/tree/fbb4c35b670bfd11a86c4cc9a528ee733af5c076) was build-checked only.

[Back to the experiment index](#experiment-index)

## Transaction and stake proofs

A light client wants to check the amount delegated to a pool without downloading every pool's stake. It also wants to check a transaction ID against the same block header. A single new 32-byte digest can support both queries. **The mainnet replay computes this digest offline.** A [private network experiment](#signed-headers-on-a-private-network) adds it to signed Praos headers. Current Cardano mainnet headers do not authenticate it.

```text
                 commitment_root
                 /             \
       transactions           consensus_state
         ordered IDs          active pool weights
```

This version limits consensus state to the active stake distribution. It requires no UTxO commitment or secondary output database. Validating nodes still need their ordinary ledger state. A node can discard the block trie after validation and keep only the stake root. Serving proofs is separate. An operator can keep the epoch tree or rebuild it from the corresponding distribution. Rebuilding a transaction proof requires the ordered IDs for that block.

### What the measurements support

**Computing both roots took 2.55 seconds alongside 326.47 seconds of ledger work across 51,770 mainnet blocks.** That is 0.78% of the ledger timer. The experiment supports testing these two commitments in a private network without requiring a UTxO commitment first. It does not establish a 0.78% network synchronization penalty.

#### Full validation

| Configuration | Ledger timer | Commitment timer | Median commitment | p95 commitment | p99 commitment |
| --- | ---: | ---: | ---: | ---: | ---: |
| Disabled | 325.35 s | n/a | n/a | n/a | n/a |
| Transaction trie | 329.05 s | 0.80 s | 12 µs | 40 µs | 75 µs |
| Active stake | 329.87 s | 1.43 s | 22 µs | 58 µs | 94 µs |
| Both and parent | 326.47 s | 2.55 s | 38 µs | 106 µs | 182 µs |

The combined run spent 4.12 ms on the initial stake tree. At the three epoch crossings, the combined timer recorded 20.26 ms, 4.53 ms and 5.16 ms respectively. The corresponding ledger operations took 3.87 s, 4.64 s and 5.72 s. Between crossings the analyser still reads the epoch from the applied state and consults the stake cache. The timer includes work forced by accessing that state. It cannot isolate the time to hash the leaves.

| Configuration | Wall time | CPU time | Peak RSS | Peak macOS footprint | Median ledger + commitment | p95 ledger + commitment |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Disabled | 456.20 s | 431.23 s | 4.79 GB | 17.57 GB | 3.21 ms | 20.01 ms |
| Transaction trie | 449.80 s | 445.93 s | 4.51 GB | 13.32 GB | 3.20 ms | 20.15 ms |
| Active stake | 473.45 s | 446.37 s | 4.94 GB | 17.07 GB | 3.27 ms | 20.34 ms |
| Both and parent | 428.78 s | 429.43 s | 4.17 GB | 13.47 GB | 3.22 ms | 20.21 ms |

There was one full replay per configuration, in the order both, disabled, transactions, stake. Whole-process results include snapshot loading, garbage collection, ledger database operations and benchmark output. The per-block columns sum the two timers before computing percentiles. Decimal units are used throughout.

Memory pressure and swapping were substantial on this laptop. The combined process finished faster than the disabled one. The observed spread exceeds the direct commitment cost. These runs cannot show a speedup or reliably quantify extra RAM or end-to-end synchronization time. They also exclude block relay, header serialization, forging deadlines and validation of a received root against a candidate header.

#### Isolated measurements

Eight fresh processes per configuration replayed the same decoded transaction IDs and four distributions. The starting mode rotated each round. The medians below cover the entire 51,770-block loop. Input parsing, the initial stake tree and CSV writing are outside the loop timer. Allocation counts include initialization and benchmark samples. Each process retains its input trace and output samples, so RSS here includes the benchmark itself.

| Configuration | Median loop | Median allocated | Median process peak RSS |
| --- | ---: | ---: | ---: |
| Disabled | 5.92 ms | 13.26 MB | 93.29 MB |
| Transaction trie | 324.73 ms | 847.50 MB | 214.07 MB |
| Active stake | 18.55 ms | 59.58 MB | 96.58 MB |
| Both and parent | 378.36 ms | 1,088.85 MB | 234.03 MB |

The isolated stake loop only rebuilds the tree three times. Its shorter duration illustrates why an estimate from pre-extracted data alone misses the cost of reading the live ledger. A separate forced-GC measurement kept the same trace reachable throughout. One packed stake tree added about 179 KB of live heap. Two consecutive epoch trees together added 372 KB. Retaining the largest transaction trie alongside them added another 181 KB. These are measurements of retained objects, not process memory limits.

#### Proofs and rollback

| Claim | Opened and verified | Median size | p95 size | Maximum size | Median verification |
| --- | ---: | ---: | ---: | ---: | ---: |
| Transaction ID at an index | 297,109 | 456 B | 871 B | 1,465 B | 3 µs |
| Pool weight in an epoch | 11,240 | 441 B | 441 B | 441 B | 7 µs |

The verifier checked every transaction and each pool once per epoch against the combined root. Proof sizes include the other subtree's digest. Transaction paths include the transaction ID in the leaf. Pool paths exclude the 36-byte claimed row. Neither number includes the authenticated header, request or transport framing. The benchmark opened proofs from trees already in memory. Pool openings had a median of 1 µs. Median transaction opening time fell below the clock's 1 µs resolution.

The rollback experiment kept the parent cache and reapplied each epoch crossing 20 times. The median times were 3.55 ms, 3.94 ms and 3.79 ms. All 60 reapplications reproduced the original root. A separate test restores the same ancestor before following two synthetic forks with different weights. The timing covers rebuilding the commitment from decoded inputs. It excludes chain database rollback, ledger recovery and fetching a competing fork.

#### Operator implications

A root payload of 32 bytes per block adds 1,656,640 bytes over this window before serialization and networking overhead. The prototype writes no persistent commitment index. It still needs normal ledger storage. Proof providers can regenerate the current epoch's tree from the active distribution. To serve historical weights after the state is pruned, they would need retained distributions, earlier ledger snapshots plus replayable blocks, or another source of historical inputs. The 2,813 raw ID and amount pairs in epoch 672 occupy 101,268 bytes before metadata or indexing.

The [private network experiment](#signed-headers-on-a-private-network) tests incorrect roots, competing branches across an epoch boundary and snapshot recovery. It measures forging and relay latency under a fixed heap limit.

### Workload and controls

The comparison uses 51,770 consecutive Conway blocks from mainnet slots `205200008` through `206246905`. This covers the end of epoch 672, both complete epochs 673 and 674, and the first 512 blocks of epoch 675. The blocks contain 297,109 transaction bodies. There are 7,579 empty blocks and the busiest has 212 transactions. All modes use the same 351,308,890 block bytes.

The Consensus 4.1 analyser starts at slot `205199980` with the original snapshot decoder. It fully applies the headers and blocks. Each enabled mode measures the computation after block application and before CSV output. The transaction timer includes collecting the ordered IDs. The stake timer includes extracting and hashing weights at epoch changes. The first stake tree is timed separately at startup. The disabled control runs the same analyser with the hook turned off. These are single-process offline measurements on an Apple M5 with 16 GB of RAM and one GHC capability.

A second implementation in Python hashes each original CBOR transaction body and computes the roots from two snapshot files. The combined Haskell replay agreed with that implementation on all 51,770 blocks. A separate Consensus 5.5 replay starting from the later snapshot agreed on the last 13,535 blocks. The second snapshot is never injected into the long replay.

The [reproduction steps](#transaction-and-stake-comparison) pin the inputs and source revisions. See the [machine-readable results](pair/summary.json) and [per-block timings](pair/timings.csv.gz).

### What a verifier would trust

Under a future protocol rule a producer would include the digest in the signed header. A validating node would derive the ordered transaction IDs and the active Praos distribution for the block's epoch, including any epoch transition, and reject an incorrect digest. A light client would need the applicable protocol version and an independently authenticated, sufficiently settled header on the intended network. It would derive the slot and epoch from that context.

An inclusion proof only establishes consistency with that digest. Accepting an unauthenticated header from the proof server would let it choose both the root and the answer. The proposed stake tree omits VRF keys, nonces, operational certificates and protocol parameters. It cannot by itself authenticate the next epoch's headers. A transaction ID proves inclusion of a body hash. It does not establish script success or the presence of an unspent output.

### Research encoding v1

Use BLAKE2b-256 for `H`. Tags are single bytes written in hexadecimal. Network magic, slot and epoch are unsigned big-endian 64-bit integers. Roots are raw 32-byte digests.

```text
H(00 || ASCII("cardano-commitments/v1") || network_magic || slot || epoch
     || 01 || transactions || 02 || active_stake)
```

This is a different domain from the [three-subtree experiment](#original-three-subtree-format). A future protocol version could assign additional tags, define a new domain and preserve the existing subtrees. The protocol would select exactly one layout at each slot. No reserved null digest or operator choice of branches is required. The 32 bytes are the root payload alone. Header serialization, block size limits and activation still need specification.

#### Transaction subtree

[CIP-0178](https://cips.cardano.org/cip/CIP-0178) proposes a dedicated header field for a Merkle Patricia trie over transaction IDs. We use its ordered indices, raw 32-byte transaction IDs, empty root and recommended rule of always hashing children. We place the transaction root below a shared parent. The node tags and nibble representation below are experimental choices. The measurements describe this implementation and do not establish byte compatibility with a future CIP implementation.

Encode each zero-based index as a shortest-form CBOR unsigned integer. Expand the bytes into high then low nibbles. The keys are prefix-free. Use canonical definite-length CBOR arrays with the following layouts. Each path is a byte string containing one byte per nibble.

```text
empty      []
branch     [0, [child_0, ..., child_15]]
extension  [1, path, child]
leaf       [2, path, tx_id]
```

A child is the 32-byte hash of its encoded node. An absent branch child is CBOR null. A branch consumes one nibble and has at least two children. An extension consumes the longest common nonempty prefix of multiple keys. A leaf holds all remaining nibbles, possibly none. The empty root is `H(80)` in hex notation. For an opening send the 32-byte stake root and the CBOR nodes from root to leaf. The verifier checks the parent, every hash and the entire requested key and value.

#### Stake subtree

Use the ledger's active pool distribution (`nesPd`). Sort by raw 28-byte pool ID. The amounts and total are integer lovelace. Use the [v0 binary tree](#original-three-subtree-format) with leaf `H(04 || index || pool_id || amount)`, ordered pair `H(05 || left || right)` and root `H(06 || count || total || top)`. The index, count, total and amount use the same 64-bit encoding as the parent. Promote an odd final node unchanged. A pool opening carries the 32-byte transaction root followed by `04 || count || total || index` and the necessary sibling hashes from leaf to root. The requester supplies the claimed pool ID and amount.

Reuse the stake tree within the epoch. On a rollback restore the tree at the common ancestor before following the competing branch. Two forks can have different weights for the same epoch. A cache indexed solely by epoch would be unsafe.

[Back to the experiment index](#experiment-index)

## Mainnet fixtures and replay commands

Use a disposable directory. For the two-subtree prototype see the [transaction and stake comparison](#transaction-and-stake-comparison). The original benchmark scripts download roughly 1.5 GB and expand a partial database. The audit exports a flat index during replay. Building the Haskell dependencies from scratch requires additional space and time.

### Build and acquire the fixture

The reference build used GHC 9.6.7, Cabal 3.12.1.0, Python 3.11.8, `cbor2` 5.6.5, [Cardano libsodium with VRF support](https://github.com/input-output-hk/libsodium/tree/dbb48cce5429cb6585c9034f002568964f1ce567), libsecp256k1 0.6.0 and BLST 0.3.14. Use the [consensus build prerequisites](https://github.com/IntersectMBO/ouroboros-consensus/blob/88ae3dbc203891130b77247d9efd0f5606da1533/CONTRIBUTING.md) with the native libraries visible to `pkg-config`. Also install Git, Bash, curl, shasum, zstd, tar and GNU or macOS `/usr/bin/time`. The system copy of libsodium may lack `crypto_vrf_ietfdraft03_verify`. The measured build used libsodium 1.0.20 plus the pinned VRF static archive. To use that layout, set `VRF_ARCHIVE` to the absolute path of the built `libsodium.a`. For a separate VRF build set `DO_NOT_UPDATE_CONFIG_SCRIPTS=1` when running `./autogen.sh` and point `PKG_CONFIG_PATH` at that installation before dependency resolution. Run the following commands from the root of this repository.

```sh
mkdir -p .work
python3 -m venv .work/venv
. .work/venv/bin/activate
python -m pip install cbor2==5.6.5
scripts/build.sh
scripts/fixtures.sh
```

The build script pins both forks and the Haskell package indexes. It includes just the experimental package from the ledger fork. The rest of the ledger dependencies come from the consensus release plan. The benchmark is built with `-fcommitment-bench`. Leaving `CARDANO_COMMITMENT_BENCH` unset selects the baseline.

The fixture is a mainnet snapshot from [epoch 674](https://aggregator.release-mainnet.api.mithril.network/aggregator/artifact/cardano-database/e5537675e997a156e9745c3b9f9dfcecab03cba1031fc487123a37a2837fbd69), immutable chunks `09535` through `09554` and the [11.2.4 mainnet configuration](https://github.com/IntersectMBO/cardano-node/tree/11.2.4/configuration/cardano). Mithril hosts the benchmark input. The proof verifier has no dependency on Mithril. The [checksums](../fixtures.sha256) identify the exact files used. They establish reproducibility, not chain authenticity. If an archive expires, put a matching copy in the indicated directory before running `scripts/fixtures.sh`.

### Transaction and stake comparison

Use the toolchain and native dependencies above. The instructions below use independent directories to avoid mixing snapshot formats. The fixture script refuses to overwrite an existing database. The analyser can delete unreadable snapshots. Only run it on the disposable copies. Allow about 3 GB for the downloaded archives, another 7 GB for the two partial databases and additional space for builds, trace files and swap.

```sh
scripts/build.sh .work/pair pair
scripts/fixtures.sh .work/pair pair
python3 scripts/pair_input.py .work/pair/db .work/pair/check/db .work/pair/runs
python3 scripts/pair_bench.py .work/pair/commitment-pair .work/pair/runs
python3 scripts/replay.py .work/pair/db-analyser .work/pair --modes pair-both pair-off pair-tx pair-stake
python3 scripts/pair_report.py .work/pair/runs .work/pair/report
python3 -m unittest discover -s scripts
```

The pair profile pins the [ledger experiment](https://github.com/jtranq/cardano-ledger/tree/ea75106906023027ca5a15cee87ac2d133967891/experimental/commitments) and the [Consensus 4.1 replay adapter](https://github.com/jtranq/ouroboros-consensus/tree/c062c2ee68624a6302ebd224c1a244177267d5c0). The earlier snapshot requires the four-field Shelley ledger state decoder. The two checkpoint archives are `mainnet-e672-i9502` and `mainnet-e674-i9537` from the [Mithril mainnet storage bucket](https://storage.googleapis.com/cdn.aggregator.release-mainnet.api.mithril.network/cardano-database/). The replay starts at slot `205199980` and uses immutable chunks from `09498` through `09548`. The [input manifest](../pair.sha256) pins both ancillary files, the chunks and both mainnet configurations. Consensus 4.1 uses the flat configuration from node 11.1.0. Consensus 5.5 uses the 11.2.4 configuration. If a URL expires, supply the matching file under `downloads/` before running the fixture script.

The Python reader uses the exact transaction body bytes and decodes only the needed snapshot fields. It compares the set snapshot to the active pool distribution and checks the total. It takes the following epoch's weights from the mark snapshot. The later checkpoint is an independent input to this reference calculation. The longer ledger replay only loads the first checkpoint.

The isolated reader takes a trusted binary trace with prefix `CCP1`, 32-bit network magic and 32-bit epoch count. Each epoch record carries the epoch and total as 64-bit values, a 32-bit count and sorted pairs of 28-byte pool IDs and 64-bit amounts. Block records follow until EOF. Each has a 64-bit slot and epoch, 32-bit transaction count and ordered 32-byte IDs. All integers are unsigned big-endian. To measure just these inputs use the first four commands and add `--trace-only` to the report command.

To repeat the independent check on the last 13,535 blocks, build the [5.5 adapter](https://github.com/jtranq/ouroboros-consensus/tree/b37109df4831b4841c149f1fedf0a296e5cc2faa) in a separate checkout. Start it from slot `205977556`. The report checks its roots against the same reference when the optional file is present.

```sh
scripts/build.sh .work/pair-check pair-check
python3 scripts/replay.py .work/pair-check/db-analyser .work/pair/check --output .work/pair/runs --modes pair-check
python3 scripts/pair_report.py .work/pair/runs .work/pair/report
```

Compare the trace and reference SHA-256 digests, epoch roots and example block roots in the generated `summary.json` with the [published report](pair/summary.json). Timing and memory will vary. The current [Consensus 6 adapter](https://github.com/jtranq/ouroboros-consensus/tree/bcd9171cc7e525ddbbb748e5929921270ee15f99) was build-checked separately.

### Replay and check

```sh
/usr/bin/time -l .work/commitment-index .work/db/ledger/205977556/tables +RTS -T -s -A32m -RTS
python scripts/buckets.py .work/db/ledger/205977556/tables
python scripts/replay.py .work/db-analyser .work --modes audit baseline combined
python scripts/transactions.py .work/db/immutable --compare .work/runs/audit.roots.csv
python scripts/stake.py .work/db/ledger/205977556/state --compare .work/runs/audit.roots.csv
python scripts/report.py .work/runs .work/report
```

Use `/usr/bin/time -v` on Linux. The first two commands independently compute the snapshot UTxO root. The three modes run sequentially. The replay driver asks the analyser to start at slot `206226640`. The expected warning about the missing snapshot at that exact slot means the analyser will reapply blocks from the older snapshot. It then measures 1,024 fully applied blocks in one pass.

For each block the analyser records the existing ledger timings, then times the three components and the combined digest before pushing the ledger state. The runtime settings are `-N1 -T -s -A64m -F2 -xn`. Startup, the initial index, audit checks, index export and final scan are outside the component timers. The ledger and commitment timers share a process and a garbage collector.

The audit compares cached stake to fresh stake on every block. It keeps the previous tree for a sample block, reapplies the net change, exports the final index and checks the final root against a full scan of the ledger tables. This rollback check covers the commitment index. It does not exercise a node chain switch.

The report recomputes the digest at every slot. It compares the combined and audit traces and checks the three sample claims. The two optional Python checks independently derive transaction and active stake roots from the original block and snapshot bytes. Files ending in `.csv.gz` contain the raw traces. The ledger timings are tab-separated microseconds. The commitment traces use comma-separated nanoseconds.

For independent process runs add `--modes baseline transactions utxo stake combined` to the replay command. Each process starts from the same downloaded checkpoint. The `baseline` run disables the hook. Compare process logs for total time and memory. The timings in the ledger CSV exclude the hook in every mode. Use `--output` to select a fresh results directory.

### Check the published proof

Use the root from the matching slot in the replay trace. This tests consistency with replay. A real client would need an independent authenticated source for that root.

```sh
root=2f623c6390784db86a6af953b012319bec51f3b6d66702b5829d640984336fa3
python scripts/verify.py results/example.json --root "$root"
python scripts/test_verify.py
python scripts/proof_cost.py results/example.json --root "$root"
```

### Compare UTxO indexes

Use the same configuration and fixture as above. Keep the original build intact. Use a second directory for the [updated ledger package](https://github.com/jtranq/cardano-ledger/tree/a375d8923e56546cf3e84c4f1dc19b35272509fd/experimental/commitments), the [control](https://github.com/jtranq/cardano-ledger/tree/857c0d77adedaa9fb4f44b39489dcc0b877b42f7/experimental/commitments) and the [release adapter](https://github.com/jtranq/ouroboros-consensus/tree/136c1d6a1373d41c01db97896c536a61914b2cee). The [newer consensus branch](https://github.com/jtranq/ouroboros-consensus/tree/d9524bb0d198fc08dcb1d0ad63ac13c2964171a8) also supports trace capture. It uses a different snapshot format.

```sh
scripts/build.sh .work/updates updates
python3 scripts/replay.py .work/updates/db-analyser .work --modes trace combined --output .work/measurements
python3 scripts/updates.py .work/updates .work .work/measurements --combined .work/measurements
```

The trace run applies 13,535 blocks starting immediately after slot `205977556`. The combined run is separate. It starts measuring after slot `206226640` and uses the packed in-memory index. The comparison checks the SHA-256 digest of the 38 MB trace before replay. It also compares the measured slots and change counts with the original audit.

The standalone runs use GHC 9.6.7, `-O2`, `cardano-crypto-class-2.6.0.0` and `+RTS -T -s -A32m`. The analyser uses its release plan with `cardano-crypto-class-2.6.0.1`. The reference contains the original index code with the timing harness added. Each executable loads the snapshot once, advances through 12,511 blocks and reuses that root for five passes. Trace decoding, warmup, CSV writing and explicit collections between passes are outside the update timers. The updated executable also runs a sixth untimed pass to measure memory before flush. The file-backed variants need about 1.6 GB of temporary disk space each and run sequentially.

Inspect `.work/measurements/report/summary.json`. To repeat the checks on existing results add `--report-only` to the last command. Omit `combined` from the replay modes and the `--combined` argument to measure only the standalone indexes. These commands never write the published results.

### Replay with compaction and recovery

Use the same mainnet fixture and a POSIX machine. The `storage` profile builds the [checkpoint implementation](https://github.com/jtranq/cardano-ledger/tree/3ef3f4cdfd0f52208d2363b839cd540194f9f859/experimental/commitments) and the [release-compatible analyser](https://github.com/jtranq/ouroboros-consensus/tree/0f2f84b03d215f72a69bce1e6c2a31d957f57e72). Keep the earlier builds in their original directories. Allow 5 GB of additional space for the two stores and traces, plus build files and any swap. Use a fresh local run directory. The stores retain their final checkpoints.

```sh
scripts/build.sh .work/storage storage
runs=.work/storage-runs
binary=.work/storage/db-analyser
python3 scripts/replay.py "$binary" .work --modes trace --output "$runs"
python3 scripts/check_roots.py .work "$runs"
python3 scripts/replay.py "$binary" .work --modes persistent control resume incremental restart --output "$runs"
python3 scripts/storage.py "$runs"
python3 -m unittest discover -s scripts
```

The trace uses the same pinned net changes as the earlier index comparison. If you already have `.work/measurements/deltas.bin`, create the run directory and copy that file into it in place of running `--modes trace`. The Python implementation checks the trace digest, reads the packed ledger snapshot, builds its own tree and applies all 322,776 changes. Run it separately from the timing runs to avoid competition for RAM.

The two long runs enable synchronous and incremental compaction respectively. The control leaves the feature disabled. The `resume` and `restart` runs reopen the previous checkpoint from each store and replay the last interval. They take the expected root from the corresponding experiment log. This tests restart consistency. A real consumer would need to authenticate that value independently. An incorrect root, block hash, network or slot prevents recovery.

The report under `$runs/report` checks every UTxO root against the independent implementation. It also checks the combined hashes, the last 1,024 blocks against the published audit and every replayed block against the original run. Checkpoints must agree across both strategies. The analyser still needs a ledger snapshot and immutable blocks on restart. The benchmark does not run a block producer or measure network synchronization.

[Back to the experiment index](#experiment-index)

## Signed headers on a private network

A pool can sign an incorrect stake total. A node that checks only the signature will miss the error. In this experiment a validating node calculates the root from its own ledger state and the received block. **The validator rejected the first block both when the producer omitted the commitment and when it signed the wrong root.** It stayed at genesis in both cases.

This is a private Conway experiment. Cardano mainnet headers do not authenticate this commitment. The experiment changes block validity on the test network and must never be used to run a public node.

### What changes in the node

The [Praos header codec](https://github.com/jtranq/cardano-ledger/commit/4d36cc26f1bd9542db73623119b2f80476ee0d35) appends the [v1 root](#transaction-and-stake-proofs) as the eleventh field of the signed header body. It adds **34 bytes per block** for a 32-byte BLAKE2b digest and its CBOR length prefix. The existing body hash and KES signature remain in place. The codec also reads the original ten-field form.

The [consensus rule](https://github.com/jtranq/ouroboros-consensus/commit/b534566f5cb636fba9852e0e12ad8f34114e3585) requires the field for Conway blocks on network magic `20261224`. It requires absence elsewhere. The producer uses the ordered transaction IDs and the active distribution after ticking to the block's slot. Each validator checks the same inputs during block application and reapplication. The digest binds the network, slot and epoch. A mismatch fails block validation with `InvalidCommitment`.

Each ledger version caches its active stake root. A new epoch clears the cache. Rollback restores the ancestor's version. Snapshot recovery derives the root again from the restored ledger. No extra database or persisted stake tree is needed for validation. A historical proof service would still need the underlying inputs.

An authenticated, settled header under this rule would let a light client verify a transaction ID or an active pool weight using the corresponding opening. A signature from a single producer cannot establish which chain the network accepted. A client still needs a way to authenticate headers. Neither subtree proves that an output is unspent or that a script succeeded.

### Signed header results

The [failure and recovery tests](devnet/scenarios.json) used a stock producer with no commitment and a modified producer that signed a digest for the wrong network. The checker reconstructed the expected root in both cases. It also reconstructed the exact wrong digest in the second case. In a separate run a relay restarted at height 35, loaded a snapshot and reached the producer's chain at height 47.

Two producers then forked from a copy of the same closed database at slot 723. Both branches crossed slot 800. The shorter producer stopped after reaching slot 802 and restarted as a relay. It rolled back 22 blocks and followed the longer branch to slot 883. This exercised a switch across a boundary. Both branches inherited the same stake distribution. The [offline fork test](#transaction-and-stake-proofs) covers different weights in the same epoch.

Across four runs the two relays received 384 payments in 469 blocks. The checker reproduced all 245 signed commitments. All 224 control headers had the original layout. The extension added 8,330 bytes to the enabled headers in total. At this encoding a million blocks would add 34 MB before indexes or transport framing.

| Elapsed time | Control median | Enabled median | Control p95 | Enabled p95 |
| --- | ---: | ---: | ---: | ---: |
| Forging | 143.5 µs | 154 µs | 328 µs | 377 µs |
| Producer adoption after forging | 1.621 ms | 1.579 ms | 4.264 ms | 4.056 ms |
| First relay after forging | 3.631 ms | 3.260 ms | 8.143 ms | 8.060 ms |
| Second relay after forging | 5.601 ms | 5.295 ms | 12.325 ms | 12.127 ms |

Median forging time rose by 10.5 µs across the pooled samples. In the first pair it fell by 8.5 µs. In the second it rose by 32 µs. For blocks containing payments the pooled medians were 149.5 µs and 158.5 µs. **Two pairs cannot isolate a stable forging cost or establish a propagation improvement.** The trials produced different numbers of blocks and the same host ran every node.

The two control producers used 1.636 and 1.635 CPU seconds for the entire run. Enabled producers used 1.672 and 1.654 CPU seconds. Maximum sampled live heap was 4.86 to 5.11 MB for control producers and 5.13 to 5.37 MB when enabled. Total GHC memory in use ranged from 45 to 59 MiB across all twelve processes. The heap cap does not bound total process memory. We did not measure process RSS.

See the [block timings](devnet/timings.csv), [summary by trial](devnet/summary.json) and [whole-process measurements](devnet/resources.csv). Allocation counts include temporary objects. Process statistics include startup, shutdown and any blocks beyond the measurement window.

The timed runs used one active pool. They cannot estimate the cost of rebuilding the full mainnet stake distribution on the first block of an epoch. The [51,770-block mainnet replay](#transaction-and-stake-proofs) measures that larger workload offline. A deployment decision would need full-size stake sets, busy blocks and independent hosts with realistic network delays. It would also need a coordinated protocol upgrade and rules for nodes that only check headers.

### Workload

We ran the same modified `cardano-node` executable with the rule disabled on network `20261225` and enabled on `20261224`. Both use the same pool keys and signed transfers. They require separate Byron delegation certificates and have different start times. We ran control then enabled and reversed the order for the second pair. Each node process ran with two GHC capabilities and a 128 MiB heap limit on one Apple M5 with 16 GB of memory.

Each run uses a producer and two successive relays connected over loopback. The benchmark covers slots 0 through 239 with 200 ms slots, 100 slots per epoch and an active slot coefficient of 0.5. It submits 96 dependent payments in pairs. Each moves 100 ADA from an enterprise address to an address already delegated to the single pool. The audit checks that the change in active stake in epoch two equals the sum transferred in epoch zero.

The [independent checker](../devnet/measure.py) reads the second relay's immutable and volatile blocks. It checks the parent chain, the exact transaction body hashes and their order. It rebuilds the transaction trie and stake tree with Python using the relay's `stakeSet` query for each epoch. It compares each extended header to that result and checks its encoded size. This cross-check still relies on the ledger for the pool weights.

Forging runs from `TraceForgingMempoolSnapshot` to `TraceForgedBlock`. Adoption runs from that event to the producer's `TraceAdoptedBlock`. Each relay measurement starts at the same forge event and ends at its own `ValidCandidate` for that hash. This includes scheduling, networking and validation. The second relay sees both hops. The checker fails if an event is missing. Percentiles use nearest rank.

### Check two headers without running a node

The [sample](devnet/boundary.json) contains adjacent signed headers at slots `199` and `201` from the first enabled trial. The earlier block contains two payments. The next is empty. Its active stake is 4,400 ADA higher because the ledger rotated the distribution at slot `200`. This increase corresponds to 44 payments in epoch zero.

With Python 3.11 and `cbor2` installed, run the following from the repository root.

```sh
python3 devnet/boundary.py results/devnet/boundary.json \
  --anchor e2287ba5bdcdb28f8c849ac046dba9b026dc89ed4d99565439f9cbadfc2a3ae9
```

The command checks the second header's hash, its link to the first header and both commitments from the full lists of IDs and pool weights. The anchor is the hash recorded by the producer at adoption. This is a test vector. The command does not verify KES, choose a chain or establish finality.

### Reproduce

Use the [native Haskell build prerequisites](#build-and-acquire-the-fixture) plus Snappy. We used GHC 9.6.7, Cabal 3.12.1.0, Python 3.11.8 and `cbor2` 5.6.5. Put the stock `cardano-node` 11.2.4 and `cardano-cli` 11.7.0.0 from the [official release](https://github.com/IntersectMBO/cardano-node/releases/tag/11.2.4) on the path. Check the archive against the published SHA-256 sums. No mainnet data is needed.

Run from the repository root. Use a fresh build directory. The [build script](../devnet/build.sh) pins four source checkouts. It runs the header and commitment tests. It also builds a separate incompatible producer that uses the wrong network identifier in the root calculation while retaining the correct network handshake and signing keys. The script restores the source afterward. Use only the named binaries below. The Cabal build directory last linked the negative test fixture.

```sh
build="$PWD/.work/header-test"
out="$PWD/.work/header-results"
bash devnet/build.sh "$build"
python3 -m unittest discover -s devnet
python3 devnet/scenarios.py "$build/honest" "$(command -v cardano-cli)" \
  "$(command -v cardano-node)" "$build/incompatible" "$out"
python3 devnet/benchmark.py "$build/honest" "$(command -v cardano-cli)" "$out"
```

The [Cabal project](../devnet/cabal.project) relaxes the consensus package's upper bound on `network-mux` to resolve version `1.2.0.0` with this release. Both scripts generate fresh test keys and listen only on loopback. Pass `--work` with a short, unused path to retain databases and logs for inspection. Keep that directory private. Fresh keys change slot leadership, so block counts and timings vary.

To extract the same example from a fresh benchmark run, pass `--work /tmp/cc-run` to `benchmark.py` and run `python3 devnet/boundary.py "$out/boundary.json" --extract /tmp/cc-run/0-20261224`. Use the new hash printed by the command for that run.

To check a rebuilt node against the original chains, keep the trial directory and run the following command. It copies the block files without the ledger snapshots and requires replay from genesis.

```sh
python3 devnet/replay.py "$build/honest" "$(command -v cardano-cli)" /tmp/cc-run/[01]-2026122[45]
```

The validator binary had a different SHA-256 checksum on a second local build. We have not established bit-for-bit build reproducibility. The rebuilt validator reproduced all four tips and active distributions and rejected both incompatible producers. Replay covered 473 stored blocks including one catch-up block per trial outside the timing window.

### Optimized private network build

Run `bash devnet/build.sh "$PWD/.work/wan-build" root-only` in a fresh build directory to use the [optimized consensus fork](https://github.com/jtranq/ouroboros-consensus/commit/f0b2ba6905ef0bb30825745efe5f187d77b09e4a). Forging and validation compute the same transaction root without retaining paths for inclusion proofs. The original build remains available for reproducing the earlier experiments.

[Back to the experiment index](#experiment-index)

## Thirty mainnet epochs and local relays

A node that validates every block needs to reconstruct the commitment even if nobody asks it for a proof. We propose four performance requirements for the two-subtree [header experiment](#signed-headers-on-a-private-network). Synchronization should take less than 1% longer. The increase in p99 latency should stay below 1 ms for both forging and validation. Peak memory should rise by less than 2%. Validation should need no additional persistent database.

**The proposal has not established mainnet readiness.** The private network changes the signed Praos header and the block validity rule. The historical mainnet experiment leaves headers and ledger rules unchanged. A deployment would require a protocol upgrade. These experiments exclude the UTxO commitment and historical proof serving.

### Mainnet results

The [optimized Linux replay](#optimized-linux-replay) repeated this workload twice in opposite orders. Both pairs met the three offline targets on that host. Elapsed time increased by 0.20% and 0.45%. Validation p99 increased by 0.159 ms and 0.157 ms. Peak RSS changed by +0.76% and −4.25%. There was no swap activity. The earlier Mac run below used a different root implementation and remains part of the evidence.

#### First comparison on the Mac

**The first pair failed the proposed performance criteria.** The two implementations agreed on every transaction, stake and combined root across all 638,103 blocks. The two Haskell runs also produced byte-identical stake inputs. The independent balance checks covered 80,486 positive pool entries. The ledger included another 4,506 zero balances.

| Measurement | Control | Enabled | Observed change |
| --- | ---: | ---: | ---: |
| Offline full replay | 7,241.27 s | 12,879.09 s | +77.86% |
| Validation p99 | 61.454 ms | 108.652 ms | +47.198 ms |
| Process peak footprint | 23.237 GB | 23.791 GB | +2.38% |
| Peak resident set | 7.381 GB | 7.258 GB | −1.66% |
| Cumulative heap allocation | 7.432 TB | 7.453 TB | +0.29% |
| Page faults | 2,046 | 19,636 | 9.6 times as many |

The [paired measurements](readiness/summary.json) used one Apple M5 with 16 GB RAM. We ran the enabled process first. Both peak footprints exceeded physical memory and swap use varied. The observed wall time difference was 5,638 seconds. The directly timed computation occupied only 53.91 seconds, or 0.42% of the enabled loop. That interval excludes indirect costs such as extra garbage collection. One sequential pair under different memory pressure cannot establish how much of the difference the implementation caused. A repeat on an otherwise idle host with enough memory for both runs and reversed execution order is necessary.

The direct computation took 51 µs at the median and 550 µs at p99. The slowest sample took 149.83 ms. The first block of each epoch rebuilt the stake tree and reached 62.51 ms. In epoch 660 the direct p99 reached 3.111 ms. These costs can be obscured by a pooled percentile. The [enabled](readiness/0-on.csv) and [control](readiness/0-off.csv) records retain each epoch separately.

### What the mainnet replay measures

The [instrumented analyser](https://github.com/jtranq/ouroboros-consensus/commit/a43139976e67d25f3bfd546e3a8c8a13abc79b33) starts from the final block of epoch 639 at slot `191116786`. It fully validates headers and applies blocks through the end of epoch 669 at slot `204076791`. No later snapshot is injected. The input includes 638,103 consecutive blocks and 5,570,192 transactions. Epoch 660 alone has 1,780,896 transactions.

The control and enabled processes use the same executable. Both emit ledger timings, the active pool balances at each boundary and fixed-width samples for every block. The control writes zeros in place of the three hashes. The enabled process builds the stake tree on the first block of each epoch and hashes ordered transaction IDs on every block. The replay clock includes trace output and garbage collection. It excludes loading the initial snapshot. Whole-process time includes startup and shutdown.

The validation measurement adds the time to compute the commitments to the time to validate each block before taking the nearest-rank 99th percentile. Historical headers contain no new field. This measures the cost of the computation during local ledger replay. It omits block download and the cost of checking an extended header. We report live node measurements separately. A difference between two p99s does not bound the worst individual block.

The [Python decoder](../readiness/archive.py) checks the index, block CRCs, header hashes, parent links, heights and body hashes. It hashes original CBOR transaction bodies and builds the transaction trie independently of Haskell. It checks the epoch counts against [Koios](https://api.koios.rest/api/v1/epoch_info?_epoch_no=640). The [report](../readiness/readiness_report.py) requires both processes to agree on all stake inputs. It compares the first active distribution to the mark snapshot decoded directly from the epoch 639 checkpoint. It compares every positive pool balance to the [public distribution for two epochs earlier](https://aggregator.release-mainnet.api.mithril.network/aggregator/artifact/cardano-stake-distribution/epoch/638). That archive omits zero balances. The stake tree includes them. After the initial checkpoint the Python stake calculation uses rows exported by the ledger. This independently tests the commitment algorithm, with one implementation of the full ledger transition.

The [input hashes](../readiness/inputs.sha256) identify the [Amaru checkpoint](https://pub-b844360df4774bb092a2bb2043b888e5.r2.dev/mainnet/index.json), mainnet configuration and immutable archives. Historical public files supply benchmark inputs and cross-checks. The on-chain rule has no dependency on Koios, Amaru or Mithril. Pinning a downloaded file identifies the experiment and does not authenticate a checkpoint for a light client.

### Reproduce the replay

To recheck the published results only, use Python 3.11 in a virtual environment from the repository root. The [pinned dependencies](../requirements.txt) support both the corpus and the archived reports. No compiler, node or mainnet download is needed for this check.

```sh
python3 -m venv .work/review-venv
. .work/review-venv/bin/activate
python3 -m pip install -r requirements.txt
python3 scripts/check_review.py --archives
```

#### Fresh ledger replay

Use the Haskell prerequisites in [the build instructions](#mainnet-fixtures-and-replay-commands), GHC 9.6.7 and Python 3.11. Use a fresh data directory with room for the compressed archives, expanded database and temporary files. Allow ample RAM for the in-memory ledger. The two full runs take hours on a laptop.

```sh
python3 -m pip install -r requirements.txt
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

### Computing the root without building proofs

For validation the node needs only the root. A [second Haskell routine](https://github.com/jtranq/cardano-ledger/commit/a8b7fab0d7562ef4df1800e7222a1d5aa86bd1ee) hashes ordered children directly. It shares the first 512 encoded indices across blocks. Longer lists use the same encoding without growing the shared table. The existing proof builder still supplies inclusion paths.

Four passes over the same decoded transaction IDs and active distributions reproduced every combined root in both modes. The median total time in the block loops fell from **6.515 s to 4.657 s** across 638,103 blocks. Cumulative allocation fell from 20.11 GB to 10.77 GB. In epoch 660 the median of the four p99 measurements fell from 397 µs to 228.5 µs. See [the per-epoch measurements](readiness/root-cost.csv).

This isolated test starts a fresh process per epoch and mode. It alternates order and excludes decoding, the initial stake build, ledger validation and sample output. The loops use precomputed IDs. These savings cannot be subtracted directly from the full replay. A preliminary run was interrupted by host sleep and was repeated in full. The initial local network and Mac replay used the original routine.

After the full report above, run the following commands to repeat the comparison. The driver checks each epoch against the previously verified sequence digest.

```sh
roots="$PWD/.work/root-build"
bash scripts/build.sh "$roots" root-only
python3 readiness/root_cost.py "$roots/commitment-pair" "$data" "$data/measure/0-on.pools" "$out"
```

### Producer and relay measurements

One producer and two relays ran on the same 16 GB Apple M5. We ran control then enabled and reversed the order in the second pair. Each process used two GHC capabilities and a 512 MiB heap limit. Each trial included 8,919 signed transfers in 1,026 measured blocks. Every node stored the [same measured chain](readiness/network/chains.json) as its two peers. Python reproduced all 2,052 signed commitments. All 2,052 control headers omitted the extra field.

| Live measurement | Control | Enabled | Observed change |
| --- | ---: | ---: | ---: |
| Forging p99 | 0.843 ms | 1.368 ms | +0.525 ms |
| Producer validation p99 | 22.339 ms | 22.336 ms | −0.003 ms |
| 90.84 ms link validation p99 | 29.146 ms | 27.791 ms | −1.355 ms |
| 209.39 ms link validation p99 | 32.111 ms | 32.924 ms | +0.813 ms |
| Producer peak RSS | 419.00 MB | 418.04 MB | −0.23% |
| 90.84 ms link peak RSS | 429.38 MB | 432.62 MB | +0.76% |
| 209.39 ms link peak RSS | 426.18 MB | 436.73 MB | +2.48% |

All 12,312 validation intervals were observed. Pooling both pairs hides a miss on the longer link. The p99 validation difference was +0.920 ms in the first pair and +1.080 ms in the second. Peak RSS on that relay rose 7.75% and 2.25% respectively. See the [per-trial and pooled results](readiness/network/network.json) and [block-level timings](readiness/network). The slowest enabled forge took 10.769 ms. These samples cannot establish a stable sub-millisecond effect.

The two modes carried about 8.46 MB of body data per trial against a target of 8.48 MB. Transactions per block at p99 were 115 in control and 114 with commitments. The maximum was 334 in control and 331 with commitments. Leadership, packing and the exact boundary slots varied. The machine changed power source during the trials. These four runs cannot substitute for repeated measurements on independently hosted nodes under a representative mix of script and payment traffic.

### Synchronization and storage

Sixteen [fresh-peer syncs](readiness/network/catchup.json) recovered the expected tip and stake. Each link had four observations per mode. Median time on the 90.84 ms link rose from 4.3974 s to 4.3985 s (+0.03%). On the 209.39 ms link it rose from 9.1332 s to 9.1460 s (+0.14%). Peak peer RSS on the longer link rose from 404.19 MB to 425.21 MB (+5.20%). One enabled chain included a trailing block beyond the measured window. These small samples cover about 1,026 blocks each. **They do not establish less than 1% additional mainnet synchronization time.**

The [database audit](readiness/network/database.json) found the same file groups in both modes. The [transition encoder](https://github.com/jtranq/ouroboros-consensus/blob/b534566f5cb636fba9852e0e12ad8f34114e3585/ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Ledger/Ledger.hs#L852-L861) omits the cached root. A node needs no new persistent database for validation. Each extended header is 34 bytes longer than the encoding of that same header without the field. That is 69,768 bytes across the measured enabled blocks. At the same encoding the historical 30-epoch window would have added 21.70 MB of raw header data before duplication, indexes and transport.

After shutdown the enabled databases occupied 22.22 to 22.26 MB per node versus 21.95 to 21.96 MB in control. All retained enabled snapshots came from epoch 1 and all controls from epoch 0. The snapshot size difference alone was about 0.22 MB per node. These directory totals do not isolate the cost per block.

### Private network design

The [workload](readiness/traffic.csv) samples 1,024 mainnet blocks stratified by transaction count. A producer accepts 8,919 signed transfers over a local submission connection. Their metadata approximates the sampled block sizes. The first transfer of each nonempty batch moves 100 ADA from an enterprise address to delegated stake. The test checks their exact order on disk and the change in active stake two epochs later. The block producer decides packing. The transfers do not simulate Plutus execution or the full mainnet UTxO set.

The [genesis weights](readiness/weights.json) assign every epoch 640 pool balance to a disposable test identity. Only the largest pool signs blocks. Each 14,000-slot epoch uses 10 ms slots with a security parameter of 700 and an active slot coefficient of 0.99. This compresses time to exercise multiple stake rotations. All three processes share one machine. Two separate relays fetch from the producer over bidirectional TCP proxies. The configured RTTs of 90.84 and 209.39 ms approximate US to Europe and US to Asia Pacific delays using [published regional measurements](https://leios.cardano-scaling.org/benchmarks/leios-40k260k-200B-2026-10-22.html). Each direction has its own ordered queue and a 100 Mbit/s serialization rate. This models latency and bandwidth without independent hosts, packet loss or competing network traffic.

Forging starts at the mempool snapshot trace and ends at the forged block trace. The validation interval runs from the start of the ledger database push to the valid candidate event for the same hash. Batches can omit an intermediate valid candidate event. The report counts unmatched observations and never imputes a zero. Relay latency from forging includes network transport. Peak RSS comes from each child process. The pooled comparison uses the highest observed RSS per role. Database sizes include regular files after shutdown. A separate cold sync test times the first connection data to acceptance of the frozen tip. It requires the same tip and active stake after rebuilding from block files alone and after syncing a new peer without a ledger snapshot.

### Rejection and recovery

The [negative tests](readiness/network/scenarios.json) used one stock producer that omitted the root and a second producer that signed a root for the wrong network. The validator rejected both first blocks with `InvalidCommitment` and adopted neither. A separate relay restarted at height 35, recovered from its ledger snapshot and caught up to height 47. The first two-producer scenario rolled back 13 blocks across the boundary at slot 800.

For the [different-stake tests](readiness/network/divergence.json), a 100 ADA payment appeared only on the branch that would lose. The producers remained disconnected for two epoch boundaries so the difference entered active stake. A checker reconstructed both signed chains using the stake snapshots from their respective nodes. The three runs used fresh keys and rolled back 63, 54 and 66 blocks. Each losing node reported the winning tip and stake root after switching. All three recovered both values again after restarting without peers.

Two preliminary setups failed to exercise this switch. With 1.2% and 1.8% of stake online, ChainSync reported `CandidateTooSparse`. The candidate needed to overtake the incumbent before the [forecast horizon](https://github.com/jtranq/ouroboros-consensus/blob/b534566f5cb636fba9852e0e12ad8f34114e3585/ouroboros-consensus/src/ouroboros-consensus/Ouroboros/Consensus/MiniProtocol/ChainSync/Client.hs#L1822-L1858). At 0.6% and 10%, the losing producer logged `TraceNoLedgerView` after a 721-slot gap. The final configuration used 2% and 22.5% with the rest offline. It kept the losing branch within the 120-block rollback limit. These are deliberately constructed recovery tests. They do not establish how often a deep fork would occur on mainnet.

### Deployment assessment

The current evidence supports further testing. It does not establish the proposed performance bounds. The [Linux pilot](#optimized-linux-replay) covers two pairs on one host. Repeat the optimized replay on independently allocated hosts and representative operator hardware. Repeat the three-host comparison over longer chains and match retained snapshot epochs across modes. Include mainnet-scale ledger state and script execution. Continue measuring first blocks separately and record whether the next root was ready.

### Reproduce the private network

Build the test binaries and obtain the matching stock node and CLI as described in [the private network instructions](#signed-headers-on-a-private-network). The checked-in demand and weights allow running this test independently of the mainnet replay. Use a short private path for node sockets and generated keys. Keep the work directory out of source control.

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

[Back to the experiment index](#experiment-index)

## Optimized Linux replay

**Both pairs met the three proposed thresholds for offline replay on this host.** Across 30 mainnet epochs the transaction and stake commitments added 5.04 seconds in one pair and 11.56 seconds in the other. Neither comparison measures network synchronization, forging or the cost of checking a new signed header.

### Linux replay results

On 24 December 2026 we ran four full validations of epochs 640 through 669 on one Linux host. Each pass processed 638,103 blocks and 5,570,192 transactions. Pair 0 ran the control first. Pair 1 ran the optimized implementation first. The table keeps control on the left in both cases.

| Measure | Pair 0 control | Enabled | Change | Pair 1 control | Enabled | Change |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Replay time (s) | 2,549.473 | 2,554.509 | +0.198% | 2,547.573 | 2,559.133 | +0.454% |
| Validation p99 (ms) | 22.467 | 22.626 | +0.159 ms | 22.523 | 22.680 | +0.157 ms |
| Peak RSS (GB) | 16.685 | 16.811 | +0.76% | 17.222 | 16.491 | −4.25% |
| Whole process (s) | 2,580.28 | 2,585.32 | +0.20% | 2,578.47 | 2,590.00 | +0.45% |
| Maximum live heap (GB) | 15.943 | 15.601 | −2.14% | 16.357 | 15.593 | −4.67% |
| Cumulative allocation (TB) | 7.4153 | 7.4275 | +0.165% | 7.4153 | 7.4275 | +0.165% |

The [paired report](readiness/linux/summary.json) uses unrounded readings. Memory and allocation use decimal units. The two control RSS readings differed by 0.54 GB. That variation is larger than the 2% margin. The second pair gives little reason to expect a memory saving.

All 30 epoch digests matched the earlier replay in both enabled runs. The independent Python implementation checked each transaction tree, stake root and combined root. The four pool exports were identical to one another and to the original Mac exports. The initial stake weights matched the checkpoint and all 80,486 positive pool entries matched the external reference. Repeating the checks on the Mac with its separately downloaded inputs reproduced the four epoch reports and the paired summary byte for byte.

### Slow blocks and epoch boundaries

| Direct commitment timer | Pair 0 enabled | Pair 1 enabled |
| --- | ---: | ---: |
| Total (s) | 20.77 | 20.99 |
| Median per block (ms) | 0.0242 | 0.0245 |
| p99 per block (ms) | 0.216 | 0.218 |
| Median on the first block of each epoch (ms) | 2.422 | 2.445 |
| Maximum on the first block of each epoch (ms) | 3.912 | 3.875 |
| Blocks taking at least 1 ms | 565 | 564 |
| Longest observation (ms) | 35.463 | 5.134 |

The analyser builds the stake tree on the first block of each epoch. All 30 first blocks took more than 2 ms inside the commitment timer in both runs. These events are too rare to determine the pooled p99. The longest observation occurred at slot `201657624` in epoch 664. The same block took 0.050 ms in the second enabled run. These measurements cannot identify the cause of the outlier.

Epoch 660 contained 1,780,896 transactions. Its direct commitment p99 was 0.356 ms and 0.358 ms. Validation p99 rose from 32.748 to 32.960 ms in pair 0 and from 32.757 to 33.104 ms in pair 1. The largest increase in any single epoch occurred in epoch 650 in both pairs, at 0.485 and 0.431 ms.

The commitment timer covers computing the roots and updating the stake cache. The elapsed replay clock also includes ledger work, garbage collection and trace output. Variation in the rest of the run can offset the time spent computing the roots. The two clocks answer different questions.

### Limits and evidence

The [earlier Mac comparison](#mainnet-results) suffered memory pressure. On Linux we changed the machine, operating system and transaction root implementation together. We cannot attribute the difference between studies to any one change. Two pairs on a single container do not establish an upper bound on production overhead. The [live network tests](#thirty-mainnet-epochs-and-local-relays) still have open performance issues. This run used the in-memory ledger backend and cannot establish persistent storage costs.

The [host and process counters](readiness/linux/pilot.json) show zero swap traffic and zero CPU steal ticks in all four passes. Host major faults were 11, 1, 0 and 4 in execution order. The container recorded no CPU throttling or memory limit events between the [initial](readiness/linux/cgroup-before.txt) and [final](readiness/linux/cgroup-after.txt) readings. The Vast.ai charge was approximately US$0.43 including storage and transfer over about 3.4 hours. This is a single rental price.

The [results directory](readiness/linux) includes per-epoch reports, a [compressed timing record for every block](readiness/linux/timings.csv.gz), [toolchain versions](readiness/linux/toolchain.txt), [Cabal package versions and flags](readiness/linux/packages.csv), [raw file hashes](readiness/linux/raw.sha256) and [published file hashes](readiness/linux/SHA256SUMS). The package list is drawn from the final Cabal plan. The full plan and original analyser files were retained privately.

### Original question and comparison

The [original protocol](https://github.com/jtranq/cardano-consensus-commitments/blob/c12f55335414bb140e407d9e05333c18a5805f17/PILOT.md) asks whether the root-only implementation adds less than 1% to full replay time on a dedicated 64 GiB Linux machine. The other two thresholds are less than 1 ms additional validation p99 and less than 2% additional peak RSS. We [recorded the change of host](https://github.com/jtranq/cardano-consensus-commitments/commit/e0ec299) before timing began. A separate signed-header test must establish the costs of forging, download and validation of the extra field.

Build the [analyser](https://github.com/jtranq/ouroboros-consensus/commit/d8de23fc89876306626142939ebb77d56ca8e942) once against the [optimized library](https://github.com/jtranq/cardano-ledger/commit/a8b7fab0d7562ef4df1800e7222a1d5aa86bd1ee). Each fresh process opens the same checkpoint at the end of epoch 639. It fully validates the next 638,103 blocks through the end of epoch 669. The [input manifest](../readiness/inputs.sha256) pins the compressed archives and configuration. Source data and independent checks are described in the [mainnet report](#what-the-mainnet-replay-measures).

The control performs the same ledger work and writes equal-width diagnostic samples with zero digests. The candidate computes the transaction root without constructing a proof trie. It builds the stake tree on the first block of each epoch. Both use the same executable and runtime settings. The time spent loading the checkpoint is excluded from the primary clock and included in the secondary process clock.

### Procedure fixed before measurement

The original target was a fresh Linux server with 8 dedicated vCPUs, 64 GiB RAM and 200 GiB local disk. See the [container trial](#linux-container-trial) for the actual allocation. Record the instance class and region. Save the toolchain versions and Cabal build plan with the run. Keep other workloads off the machine. Check for memory limits and leave swap disabled. The pilot records the binary and input manifest hashes, architecture, CPU model, available CPU count, kernel, memory and host counters. Use the same GHC runtime options as the earlier replay, including one capability. The extra cores primarily help with compilation.

First run 128 blocks with the original proof builder and then the root-only code. The slot, epoch, all three digests and complete pool balances must match. Discard their timings. Leave the operating system page cache in place between processes. The stake cache starts empty every time. Make four full passes in the order below.

| Pair | First process | Second process |
| --- | --- | --- |
| 0 | Control | Optimized |
| 1 | Optimized | Control |

Keep every completed process and retain diagnostics for incomplete ones. Stop if any measured interval has swap input or output, if the binary changes, if the process fails, or if the time allowance is exhausted. Report host major faults and CPU steal time for each interval. A major page fault can involve an ordinary file, so it alone does not establish swap activity. A clock interruption, restart or missing interval makes the affected comparison inconclusive. Report that failure and identify any new attempt separately.

Both enabled runs must reproduce all 30 [published sequence digests](readiness/0-on.csv). Each digest covers the ordered slots and combined commitments of one epoch. Independently recompute the trees in Python, check the first active distribution against the checkpoint and compare every positive pool balance to the reference data. All four pool exports must agree byte for byte.

### Analysis and reporting

For each pair publish both raw readings, the percentage change in elapsed replay time, the percentage change in peak RSS and the difference of nearest-rank per-block validation p99s. Divide each percentage change by its own control. Include the direct commitment timer, first block in each epoch, epoch 660, cumulative allocation, maximum live heap and total process time. Keep the slowest samples. Never infer synchronization overhead by dividing the commitment timer by total runtime.

A pair at or above a threshold is an observed miss. A pair below it is a point estimate. Two pairs cannot establish precision at these margins. Report both pairs even when they disagree. Blocks in one process share caches and garbage collection. They are not independent trials.

For a confirmatory study, fix a new sample size from independent pilot runs before collecting the evaluation set. Randomize and balance execution order within each host. Repeat on independently allocated hosts and representative operator hardware. Use the paired run as the unit of analysis. Report one-sided 95% upper confidence bounds by host class and workload. Require the upper bound for **every** primary measure to be strictly below its threshold. Treat inadequate precision as inconclusive.

Independently test a production-like signed-header build against an unmodified node and the instrumented control. Use separate producers and relays with measured delays and contention. Include real script workloads, full-size stake and UTxO state, block download, epoch crossings, restarts, invalid roots and competing chains. Measure header bytes, network traffic and database growth at matching snapshot epochs. The absence of a new database does not imply zero additional storage.

### Linux container trial

The original design specifies a dedicated 64 GiB machine. For the first Linux run we use one verified Vast.ai host in Japan with an Intel Core i7-12700. The offer allocates the entire GPU capacity of this machine. The experiment uses only the CPU. The Ubuntu 24.04 container has a 215 GiB writable filesystem and a memory limit of 129,335,558,144 bytes. The host has swap configured. The container has a swap limit of zero. The existing stop rule still applies to any host swap activity during a measured interval.

Run all six processes with `taskset -c 0,2,4,6,8,10,12,14` on this host. That selects one logical CPU per physical core. Check the topology with `lscpu -e=CPU,CORE,MAXMHZ` before choosing a mask on another machine. The analyser still uses one GHC capability. Capture the cgroup CPU and memory counters before and after the experiment. Leave the host frequency governor unchanged.

The container had more memory than the original target. CPU affinity limits where the processes run but does not exclude host activity on those cores. Shared host counters, frequency variation and container storage can all affect the result. This trial cannot establish performance on the originally specified machine. The input manifest, binary comparison, process order, thresholds and rejection conditions were unchanged.

### Reproduce the pilot

From the research repository root, use the [native build prerequisites](#build-and-acquire-the-fixture) and [Python dependencies](#reproduce-the-replay). Install GNU time and GNU coreutils. On Ubuntu 24.04 install `liburing-dev` for the Linux build. The in-memory run does not use the LSM backend. This trial built the pinned Cardano fork of libsodium 1.0.18 directly. Its `libsodium.pc` was first on `PKG_CONFIG_PATH`. Leave `VRF_ARCHIVE` unset with this layout. Use fresh build, input and output directories. The command below requires an absolute Unix timestamp in `REPLAY_STOP_AT`. Leave time for report generation, copying results and removing any rented server. The deadline stops replay processes only. It does not destroy a machine or stop provider billing.

```sh
set -eu
build="$PWD/.work/linux-build"
data="$PWD/.work/linux-input"
run="$PWD/.work/linux-run"
: "${REPLAY_STOP_AT:?Set the absolute replay cutoff in Unix seconds}"
JOBS=12 bash scripts/build.sh "$build" cloud
python3 readiness/fixtures.py "$data"
python3 readiness/archive.py "$data" --keep-from 8844
taskset -c 0,2,4,6,8,10,12,14 python3 readiness/pilot.py "$build/db-analyser" "$data" "$run" --deadline "$REPLAY_STOP_AT"
```

Verify `results/pilot.json` has `verified` set to `true` before interpreting the comparison. That flag covers data checks and successful completion only. Retain the entire run directory privately, including raw samples, ledger timing files, pool exports and logs. Publish the machine description, checksums and sanitized reports. A second analyst can regenerate the paired report from the raw files with `python3 readiness/readiness_report.py "$data" "$run" "$run/recheck" --rounds 2`.

### Reviewing the timings

To recheck the published data after installing the Python dependencies, run these commands from the repository root.

```sh
(cd results/readiness/linux && sha256sum --check SHA256SUMS)
python3 readiness/pilot_timings.py results/readiness/linux
```

The [timing exporter](../readiness/pilot_timings.py) joins the four sets of analyser outputs on epoch, slot and transaction count. It keeps the ledger time in microseconds and the commitment timer in nanoseconds for each block. Compute validation time in nanoseconds as `1000 * ledgerUs + hookNs` before taking the percentile. The control includes the timer overhead. The elapsed replay and peak RSS measurements come from separate process counters.

Run `python3 readiness/pilot_timings.py "$run/results" --export-from "$run"` after a successful pilot. Run the same command without `--export-from` to check a published timing archive against the epoch and process reports. This checks the arithmetic and consistency of the published data. Verifying the commitments themselves requires the mainnet inputs and analyser output.

[Back to the experiment index](#experiment-index)

## Three-host pilot

The [Linux replay](#optimized-linux-replay) used historical headers. A node that actually signs and checks the extra field also has to forge blocks, send them to peers and synchronize from other nodes. This pilot exercises those paths in a private Conway network.

See the [longer three-host trial](#longer-trials-across-three-hosts) for the compact implementation on two real network routes.

### Pilot network results

**The pilot missed the proposed synchronization, latency and memory targets.** All five full runs converged. Python reproduced all 1,533 signed commitments from the two enabled runs. The control and stock nodes omitted the field. The database layout stayed the same.

We [published the procedure](https://github.com/jtranq/cardano-consensus-commitments/blob/ed83638/WAN.md) before measuring. Each run used the same 8,919 signed payments over four short epochs. Each of the three relay stores contained the same adopted chain within a run. An observer restarted from its partial database and synchronized twice from empty databases. All 15 attempts recovered the expected tip and stake.

| Run in execution order | Adopted blocks | Other blocks forged | Resume (s) | Cold starts (s) |
| --- | ---: | ---: | ---: | ---: |
| Control 0 | 829 | 270 | 7.65 | 10.04, 9.73 |
| Enabled 0 | 749 | 263 | 7.14 | 9.74, 10.41 |
| Enabled 1 | 784 | 219 | 6.53 | 9.97, 9.50 |
| Control 1 | 783 | 222 | 6.11 | 9.62, 10.04 |
| Stock 11.2.4 | 828 | 248 | 6.45 | 8.90, 9.23 |

#### Synchronization and memory

We trimmed only empty tail blocks to compare 749 adopted blocks with every payment intact. All four sources replayed to their expected tips and stake roots. The observer in Quebec fetched each chain from Japan four times in alternating order. All [16 measurements](readiness/wan/matched.json) reached the expected tip and stake.

| Enabled versus control | Pair 0 | Pair 1 | Proposed limit |
| --- | ---: | ---: | ---: |
| Median cold sync | 9.315 to 9.639 s | 8.864 to 9.211 s | |
| Change in elapsed time | +3.48% | +3.91% | <1% |
| Change in median peak RSS | +1.64% | +3.87% | <2% |
| Change in maximum peak RSS | +8.49% | −2.26% | <2% |
| Change in median bytes exchanged | +0.54% | +0.52% | |

Median elapsed time increased by 324 and 347 ms. These are short samples on one route. Individual timings overlap. Block packing, leadership and network conditions vary even at equal height. These observations cannot isolate the time spent hashing or predict a mainnet sync penalty.

The largest increase in peak resident memory among live producers and relays was 3.08% in pair 0 and 1.26% in pair 1. The resumed observer rose 6.27% in pair 1. The separately built stock release used 281 to 299 MiB across the six live roles. The experimental binary with commitments disabled used 327 to 369 MiB. A stock build with the same dependencies and compiler flags would help explain that gap. The two paired comparisons use the same executable to isolate the rule change.

No extra database or proof index was required. Each signed field adds 34 bytes per block or 25,466 bytes to one copy of 749 headers. Total database sizes also include losing forks, snapshots and duplicate blocks across stores. The enabled relay stores occupied 30.17 to 31.62 MiB. This experiment excludes historical proof serving.

#### Forging and validation

These are changes in p99 milliseconds on the same host. The proposed limit is less than 1 ms in each role. All 4,119 forge intervals in the paired trials were available. Of 18,870 possible adopted block and node combinations, 1,122 lacked a paired validation interval. We excluded missing observations. Batching can affect this sample.

| Pair | Site | Forging | Producer validation | Relay validation |
| --- | --- | ---: | ---: | ---: |
| 0 | Japan | +0.152 | +2.352 | +0.346 |
| 0 | Quebec | +1.997 | −4.099 | +8.691 |
| 0 | Italy | +6.236 | +11.692 | +2.907 |
| 1 | Japan | +2.149 | −1.188 | +0.340 |
| 1 | Quebec | +0.522 | +0.260 | +6.720 |
| 1 | Italy | +0.795 | +9.123 | −8.061 |

**The first local forge after an epoch transition is worth investigating.** In an exploratory breakdown, 9 of 18 such forges exceeded 1 ms with commitments enabled. None of the 18 controls did. The median was 1.551 ms versus 0.199 ms. This comparison excludes genesis. Looking only at subsequent forges in each epoch, the largest increase in p99 was 0.690 ms. The table above includes every forge.

The [stake cache](https://github.com/jtranq/ouroboros-consensus/blob/f0b2ba6905ef0bb30825745efe5f187d77b09e4a/ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Ledger/Commitment.hs#L36-L63) resets at epoch boundaries. A producer might already have processed a peer's block before its first local forge. Instrument cache misses and time the stake rebuild directly before changing when it runs. A separate follow-up should measure validation and synchronization over longer chains with a mainnet-sized ledger and script execution. These four accelerated epochs make boundary work unusually frequent.

#### Network and recovery

The private network ran on three independent Ubuntu 24.04 hosts. We used direct SSH tunnels between hosts and bound Cardano ports to loopback. Japan used a Ryzen 9 7900, Quebec an i5-11400 and Italy an EPYC 7452. Each node used two GHC capabilities and a 2 GiB heap limit. Host swap counters did not change across the full runs. No container recorded an out-of-memory kill.

Across the paired trials the fastest probe round trips ranged from 108 to 240 ms. Estimated median time from forging to validation by a remote relay ranged from 329 to 758 ms across routes. Route p99 ranged from 0.596 to 3.381 s. These intervals include network transit, block retrieval and validation. Clocks and asymmetric routes limit their precision.

The initial 85-second rehearsal failed to converge. The relays shared 30 blocks before splitting. Japan and Quebec adopted 49 blocks with 707 payments. Italy adopted 37 with 222 payments. The relays logged `CandidateTooSparse`. With `k=32` the [forecast window](https://github.com/jtranq/ouroboros-consensus/blob/f0b2ba6905ef0bb30825745efe5f187d77b09e4a/ouroboros-consensus/src/ouroboros-consensus/Ouroboros/Consensus/MiniProtocol/ChainSync/Client.hs#L1822-L1858) can prevent comparison of competing chains. We retained the [rehearsal](readiness/wan/rehearsal.json.gz) separately. None of the five scheduled runs with `k=200` logged that exception. The pilot did not isolate the cause of the rehearsal split.

The [separate single-host checks](readiness/wan/scenarios.json) rejected both a missing root and a validly signed header containing an incorrect root before adoption. A snapshot restart advanced from height 35 to 47. A fork switch rolled back 17 blocks across an epoch boundary. In [three stake-changing forks](readiness/wan/divergence.json) the losing branches rolled back 73, 59 and 51 blocks. Each removed a 100 ADA payment and recovered the expected stake root after restart.

#### Evidence and cost

The [summary](readiness/wan/summary.json) includes each role, site and route. The [site exports](readiness/wan/) contain signed headers, transaction IDs, pool weights, trace timestamps, resource measurements and synthetic payment bytes. The [event counts](readiness/wan/events.json) include fork switches and sparse candidate exceptions. The [host records](readiness/wan/hosts.json) include binary hashes and resource limits. The [package list](readiness/wan/packages.json.gz) records Cabal versions and dependencies.

Vast.ai reported **$2.184** for this pilot, including the build and rehearsal. Compute cost $1.842, disk cost $0.316 and transfers cost $0.026. All three instances were destroyed after export. Estimating ongoing operator costs requires representative hardware and sustained workloads.

### Design fixed before measurement

Use three independent Linux hosts in Asia, North America and Europe. Each site runs one signing pool and a relay. Site B also runs an observer. The producer and its local relay connect over loopback. Each relay dials the other two relays through private TCP tunnels. The observer fetches from A across the real network. Both directions of each outgoing relay connection pass through a 100 Mbit/s queue with a nominal 0.01 ms round trip added. Peers share a host within a site.

Run a short rehearsal before measuring. Then run the same optimized executable with the original ten-field header on the control network and the signed eleven-field header on the enabled network. The private network magic selects the rule. Run control then enabled in pair 0. Reverse the order in pair 1. Use fresh databases and the same disposable keys and demand for each run. Run the stock node separately as a compatibility and performance reference. Preserve incomplete runs as diagnostics and identify retries separately.

Assign the three largest of the 2,875 active pool weights from epoch 640 to signing pools. Use 75 ms slots, 4,000 slots per epoch, security parameter 200 and active slot coefficient 0.99. Stop signing after 1,125 seconds. Submit 8,919 signed transfers in 1,024 batches with demand sampled from [30 mainnet epochs](readiness/traffic.csv). Transfers form a chain of change outputs. After a fork the sender can reoffer the signed suffix from the current unspent output. Require the entire payment sequence in order on the adopted chain. This exercises real signatures, spending, competing forks and stake rotation. It omits the mainnet UTxO population and Plutus workload. The accelerated schedule deliberately puts pressure on propagation.

### Measurements

Measure the time from the mempool snapshot to the forged block for all observed forges including losing forks. For each producer and relay measure the time between the ledger database push and valid candidate events for each adopted block. Pair by hash. Report absent intervals separately. ChainDB can validate a batch without emitting a completion event for every intermediate block. Use nearest-rank p99 per role and per site. Record per-process peak RSS, CPU, allocation, database layout and snapshot epochs. Keep the change in stored header size separate from measured traffic.

Estimate cross-host propagation from the forge event to remote relay validation. Estimate clock offsets from the shortest of nine application round trips in each direction before and after the live run. Use the midpoint of the two offset estimates. Asymmetric routing and clock drift can bias one-way timing. Use only local clocks for the acceptance metrics.

Stop the observer after 38% of the live interval. At the frozen tip restart from its database, then synchronize twice from empty databases. Validate the final tip and active stake. These chains will vary in length. For a separate cold comparison take the shortest adopted chain length across the four paired runs and reconstruct each prefix from its exact signed block bytes. Require every prefix to retain all the same payments. Confirm every source recovers the expected tip and stake. Synchronize a new peer four times per prefix. Alternate the forward and reverse execution orders. Compare median elapsed times from the first connection data to validation of the target hash. Record median and maximum observer RSS. Even with matching counts the block contents, slot intervals and packing can vary.

Recompute transaction, stake and combined roots independently in Python. Check the adopted chain against all three relay stores and compare the change in active stake to first-epoch payments. Run separate invalid-header, restart and competing-fork tests on the same build. Record failed checks. The [proposed thresholds](#thirty-mainnet-epochs-and-local-relays) are strictly below 1% additional sync time, 1 ms additional forging and validation p99, and 2% additional memory with no additional persistent database. Report each pair and role. This pilot estimates variability and cannot establish these bounds for production hardware.

### Reproduce the three-host pilot

On Linux install the Protocol Buffers compiler (`protobuf-compiler` on Ubuntu), Snappy and liburing development packages alongside the [native prerequisites](#build-and-acquire-the-fixture). We used GHC 9.6.7, Cabal 3.12.1.0, protoc 3.21.12 and Python 3.12.3.

Use the [optimized private build](#optimized-private-network-build), the same node binary on the three hosts and the [Python dependencies](#reproduce-the-replay). The stock reference is Cardano node 11.2.4. Use CLI 11.7.0.0. Choose a new fixture directory under a private parent. Generate one fixture with the following command from the repository root.

```sh
python3 readiness/wan.py prepare "$cli" results/readiness "$fixture"
```

Use one copy per site. Give each site the genesis files and only its own disposable signing material under `seed/pools-keys/pool1` at A, `pool2` at B and `pool3` at C. Only A needs the signed payments and transaction IDs. Keep private keys off public repositories.

Number A, B and C from zero. Each site listens on loopback ports 24100 plus its index for the relay and 24200 plus its index for the clock echo service. Forward the other two sites' corresponding ports over private tunnels to the same loopback ports locally. Also forward ports 24300 through 24303 from A to B for the matched sync. Keep the hosts' clocks synchronized. Launch one worker per site at least 30 seconds ahead of a common Unix start timestamp. Use a fresh directory per run and private paths short enough for Unix sockets.

```sh
python3 readiness/wan.py trial "$node" "$cli" "$fixture" "$runs/$label" "$site" "$mode" "$start"
```

Use lowercase site names. Run `0-off`, `0-on`, `1-on`, `1-off` with mode `off` or `on` as indicated. For the separate `stock` run use the stock binary with mode `stock`. Use `smoke-on` in mode `on` with `--quick` for the rehearsal. The worker produces `worker.json` and retains the local logs and database. Transfer the site exports to the analysis machine. Retain the four paired directories on the hosts until the matched comparison finishes.

Save each exported `worker.json` under `$exports/$label/$site/` on the analysis machine. Collect and verify the live runs before starting the matched synchronization step.

```sh
out=results/readiness/wan
python3 readiness/wan_report.py "$out" --pack "$exports" "$fixture" --output "$out/summary.json"
```

Copy `$exports/schedule.json` to A and B. On A run `python3 readiness/wan_sync.py sources "$node" "$cli" "$runs" schedule.json --seconds 1800`. After it reports four recovered tips, on B run `python3 readiness/wan_sync.py observer "$node" "$cli" "$runs" schedule.json`. The sources stop after 30 minutes with this setting or on creation of `$runs/sync.done` at A. Copy `$runs/matched.json` from B into the results directory. Regenerate the report with `python3 readiness/wan_report.py "$out" --output "$out/summary.json"`.

Run the [rejection and fork checks](#reproduce-the-private-network) with the same optimized build on one host. To verify the published checksums, run `(cd results/readiness/wan && shasum -a 256 -c SHA256SUMS)`.

Run `python3 readiness/wan_report.py results/readiness/wan` to check published data without hosting a network. This verifies the synthetic payment signatures and transaction IDs. It checks the header chain, roots against exported pool weights, observer endpoints and reported measurements. It does not independently verify KES signatures, execute the transactions or authenticate the test network.

[Back to the experiment index](#experiment-index)

## Preparing the next stake root

An epoch can start with two competing blocks. Each producer needs the active stake root before signing its own header. Building the tree at that instant puts all the work on the first forge. The [three-host pilot](#three-host-pilot) found slow first forges and could not separate cache misses from other work.

See the [single-host Linux repeat](#stake-preparation-on-linux) for the same experiment without swap and the additional comparison with timing markers compiled out.

### Local results

**The node had a prepared root at all six epoch transitions in the two combined runs.** Forging p99 increased by 0.143 ms and 0.151 ms. The tests still exceeded the proposed validation and memory limits. This is a local diagnostic experiment. It does not repeat the three-host synchronization trial.

#### Cold stake construction

We built each of 30 mainnet stake roots ten times with each implementation. All 600 results matched both the independently computed roots and the [archived replay](readiness/0-on.csv). The [samples](readiness/isolation/pools.csv) measure elapsed time and cumulative heap allocation per construction from decoded rows.

| Median per epoch | Proof tree | Streaming root | Reduction |
| --- | ---: | ---: | ---: |
| Time | 3.470 ms | 2.996 ms | 13.6% |
| Bytes allocated | 10,924,792 | 9,341,360 | 14.5% |

This isolates construction from ledger processing. Heap allocation counts bytes allocated over time. Peak resident memory is measured separately for the live nodes.

#### Four private networks

We followed the [published design](https://github.com/jtranq/cardano-consensus-commitments/blob/ef2cfdc/ISOLATION.md). All eight runs contained 1,026 measured blocks and all 8,919 payments in order. The producer and both relays stored the same [measured header sequence](readiness/isolation/chains.json) within each run. Python checked the selected commitment rule in all three databases. Every measured block had a forging interval and all three validation intervals.

| Pair | Mode | Forging p99 | Producer validation p99 | Near relay validation p99 | Far relay validation p99 |
| --- | --- | ---: | ---: | ---: | ---: |
| 0 | Baseline | 0.626 ms | 17.310 ms | 18.796 ms | 19.290 ms |
| 0 | Transactions | 0.704 ms | 19.610 ms | 20.664 ms | 18.491 ms |
| 0 | Stake | 0.576 ms | 17.810 ms | 19.622 ms | 22.645 ms |
| 0 | Combined | 0.769 ms | 17.708 ms | 21.272 ms | 17.503 ms |
| 1 | Combined | 0.781 ms | 16.919 ms | 21.422 ms | 26.352 ms |
| 1 | Stake | 0.683 ms | 25.046 ms | 21.957 ms | 25.188 ms |
| 1 | Transactions | 0.738 ms | 14.965 ms | 19.333 ms | 24.656 ms |
| 1 | Baseline | 0.630 ms | 16.486 ms | 24.332 ms | 21.418 ms |

The first combined forge at startup took 3.449 and 3.778 ms. Every subsequent epoch's first forge took 0.141 to 0.222 ms. Both combined runs recorded one initial miss and 1,025 hits per validator. The stake-only runs also had no misses after startup. The [forced fallback test](readiness/isolation/partial.json) crossed two short boundaries without finishing any root in advance. All 119 headers verified, including the 100 ADA change to active stake.

The [phase data](readiness/isolation/summary.json) separates transaction hashing, cache lookup or rebuild, root combination and the next epoch's preparation. Summing these marked validation intervals per block before taking p99 gave 0.147 to 0.191 ms across the six combined-mode processes. Individual slots can still take longer. Ten of 6,156 combined validation samples spent at least 1 ms in the marked intervals, including all six initial cold builds. The intervals include any overlapping runtime pauses and instrumentation. They exclude ledger application and work outside the markers.

The largest combined increase in end-to-end validation p99 was 2.476 ms on the near relay in pair 0 and 4.934 ms on the far relay in pair 1. The far relay's ledger application p99 also rose from 14.901 to 21.716 ms in pair 1. These percentiles can describe different blocks. Subtracting them would not isolate the cause. Look next at tail blocks with matched inputs, GC overlap and scheduling delays.

The largest combined increase in peak RSS was 0.55% in pair 0 and 11.33% in pair 1. The baseline producer's peak fell from 394.5 to 357.5 MiB between rounds while the combined producer's peak rose from 392.5 to 397.9 MiB. The [database layout](readiness/isolation/database.json) stayed the same within each role. The signed field still costs 34 bytes per block.

All processes shared a 16 GiB Apple M5 running macOS 26.4. The host recorded swap activity during the run. Each node used two GHC capabilities with a 512 MiB heap cap. The relays used simulated round trips of 90.84 and 209.39 ms. Leadership, elapsed time, block packing and the number of epoch boundaries varied across runs. The compressed phase traces store slot, phase, start and end in process-relative nanoseconds. GC windows and process resource counters include startup and shutdown. The trace build adds overhead. Neither these timings nor the earlier Linux replay demonstrate compliance with the full acceptance criteria.

#### Recovery and rejection

The uninstrumented build [rejected both invalid headers](readiness/isolation/scenarios.json) before adoption. One omitted the field. The other signed the digest for the wrong network. We reused the pilot's incompatible fixture and stock release as peers. The snapshot test progressed from height 35 to 47. A competing chain rolled back 14 blocks across an epoch boundary.

Three additional [stake-changing forks](readiness/isolation/divergence.json) rolled back 48, 66 and 67 blocks. Each removed a 100 ADA payment. After each switch and restart the node recovered the winning block hash and stake root. The new fork tests ran with an in-memory cache and the original snapshot encoding.

#### Check the published measurements

The [environment record](readiness/isolation/environment.json) includes the source revisions, binary digests, run order and host swap counters. The report recomputes statistics from exported measurements and checks the cold stake digests against the earlier replay. Repeating the header checks requires the node databases from a fresh run.

```sh
(cd results/readiness/isolation && shasum -a 256 -c SHA256SUMS)
python3 readiness/isolation_report.py results/readiness/isolation
```

### Implementation

The [ledger library](https://github.com/jtranq/cardano-ledger/commit/241b6e53af5721e3bc0934fc19e558c5ea8ba688) hashes ordered pools using a running count, the previous key, a checked stake sum and at most one digest per subtree size. Adjacent completed subtrees merge left to right. At the end the smallest outstanding subtrees merge first to preserve the existing rule for odd counts. This computes the same BLAKE2b-256 root without retaining proof paths. A proof server can still use the original tree builder.

In [Conway's epoch rule](https://github.com/jtranq/cardano-ledger/blob/4d36cc26f1bd9542db73623119b2f80476ee0d35/eras/conway/impl/src/Cardano/Ledger/Conway/Rules/NewEpoch.hs#L174-L188), the outgoing state's `ssStakeMarkPoolDistr` becomes the next active `nesPd`. The [consensus fork](https://github.com/jtranq/ouroboros-consensus/commit/190331c15fd401472fcbb68a40034fde99bc68dd) consumes up to 16 entries from that ordered map per applied block after the current commitment has passed validation. This spreads 2,875 pools over 180 blocks. The batch size is an implementation choice. Neither it nor the progress changes the header bytes or the validity rule.

Each ledger version holds its own active root and progress. A rollback restores both with the parent. A tick can promote a completed digest only for the immediate successor of its source epoch. If work is incomplete, the epoch jumps, or the node reloads a snapshot, the next check uses the active distribution directly. Preparation never trusts a peer's digest. The cache stays out of the snapshot and requires no new database.

### Separating transaction and stake costs

Keep the [original acceptance criteria](#thirty-mainnet-epochs-and-local-relays) unchanged. Synchronization must increase by less than 1%, forging and validation p99 by less than 1 ms each and memory by less than 2%. No extra persistent database is allowed. A deployment assessment still requires at least 30 consecutive mainnet epochs and representative multi-node tests with realistic network conditions, state and script execution.

Build one diagnostic executable. Run the same 8,919 synthetic payments and epoch 640 pool weights on a local producer and two relays with independent simulated paths. Use the [original local workload](#private-network-design) and fresh databases. Run the following configurations in order and then reverse the order. Use the same keys and transaction bytes across modes. The network magic selects the rule. A signed header cannot select a weaker check.

| Mode | Private magic | Signed field |
| --- | ---: | --- |
| Baseline | 20261225 | Absent |
| Transactions | 20261226 | Transaction root and 32 zero bytes |
| Stake | 20261227 | 32 zero bytes and active stake root |
| Combined | 20261224 | Both roots as in the original private network |

The last three modes combine the two inputs into one context-bound digest. They each add 34 bytes. The single-subtree modes exist only to measure cost. Measure the transaction computation, active stake cache hits and misses, preparation batches and combination separately. Record the ledger transition to the outer result constructor, the existing end-to-end trace intervals, garbage collection intervals, total heap allocation, RSS and database layout. Timing markers add work. These runs help attribute costs and cannot establish acceptance.

### Reproduce stake preparation

Use the [build prerequisites](#reproduce-the-three-host-pilot) with Python 3.11 or newer. Each build uses a fresh directory. The trace build enables GHC event markers. The plain build compiles them out.

```sh
plain="$PWD/.work/plain"
trace="$PWD/.work/trace"
cli="$(command -v cardano-cli)"
lab=$(mktemp -d /tmp/cc-phase-XXXXXXXX)
out="$PWD/.work/diagnostics/isolation"
mkdir -p "$(dirname "$out")"
cp results/readiness/0-on.csv "$(dirname "$out")"
bash devnet/build.sh "$plain" precompute
bash devnet/build.sh "$trace" trace
python3 readiness/testnet.py "$trace/honest" "$cli" results/readiness "$out" \
  --isolate --trace --rounds 2 --work "$lab/network"
python3 readiness/audit_network.py "$lab/network" "$out" --isolate --rounds 2
python3 readiness/partial_epoch.py "$trace/honest" "$cli" results/readiness "$out/partial.json"
python3 devnet/scenarios.py "$plain/honest" "$cli" "$(command -v cardano-node)" "$plain/incompatible" "$out"
python3 readiness/divergence.py "$plain/honest" "$cli" "$out"
```

Use the active pool rows from the [historical replay](#reproduce-the-replay) in `$data/measure/0-on.pools`. Build the benchmark against the same pinned library. We linked the local Mac builds with the Cardano libsodium archive. If using that archive, include the same linker option in both Cabal commands. Each sample evaluates a cold digest from decoded pool rows. Alternate the order of the two implementations over ten rounds. Check both against Python and the published per-epoch roots.

```sh
(cd "$trace" && cabal build exe:commitment-pair)
bench=$(cd "$trace" && cabal list-bin exe:commitment-pair)
python3 readiness/pool_cost.py "$bench" "$data/measure/0-on.pools" results/readiness/0-on.csv "$out/pools.csv"
python3 readiness/isolation_report.py "$out" --write
python3 readiness/isolation_report.py "$out"
```

[Back to the experiment index](#experiment-index)

## Stake preparation on Linux

The [Mac experiment](#preparing-the-next-stake-root) showed occasional large differences in validation latency and peak resident memory. The host also swapped memory during the experiment. To find out whether the differences persist we repeat the comparison in a Linux cgroup with swap disabled. We also build the same source without the extra GHC event markers.

**Removing swap and commitment tracing did not resolve the validation and memory misses.** In the two plain-build comparisons the largest validation p99 increases were 4.718 ms and 3.926 ms. Peak resident memory rose by up to 4.39% and 6.66%. Forging stayed within the proposed limit. One of four cold synchronization comparisons exceeded the limit.

We ran the [published design](https://github.com/jtranq/cardano-consensus-commitments/blob/8822cfb61ae6755f944ffc599a1bc08149eb80c0/LINUX.md) on one Vast.ai Linux host. A Ryzen 9 7900 provided 12 physical cores. We used one hardware thread per core and a container with a 119.95 GiB memory limit. The rental covered the full advertised machine. We could not independently exclude host background activity. Both [plain](readiness/linux-plain/environment.json) and [trace](readiness/linux-trace/environment.json) runs recorded zero host swap traffic and zero CPU quota throttling. The cgroup prohibited swap throughout.

The [fixed schedule follow-up](#fixed-block-schedule-and-compact-cache) compares both cache representations with the same signed workload.

### Live node results

Each of 16 runs processed 8,919 synthetic payments in 1,026 measured blocks. The producer and two relays agreed on each measured header sequence. An independent Python implementation checked the selected rule in all three databases. Across both builds we observed all 16,416 forging and 49,248 validation intervals.

The table reports changes from the baseline in each pair using the [plain build](readiness/linux-plain/summary.json). Each latency is the difference between two p99 values. The last column uses the largest increase across the three processes. The near and far links simulate round trips of 90.84 ms and 209.39 ms.

| Pair | Mode | Forging | Producer validation | Near validation | Far validation | Largest peak RSS increase |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 0 | Transactions | +0.093 ms | +0.715 ms | +2.129 ms | −2.023 ms | 3.47% |
| 0 | Stake | −0.086 ms | +2.456 ms | +0.675 ms | −3.674 ms | 3.45% |
| 0 | Combined | 0.000 ms | +4.718 ms | +4.131 ms | −3.001 ms | 4.39% |
| 1 | Transactions | +0.167 ms | −1.972 ms | +4.193 ms | +0.942 ms | 6.37% |
| 1 | Stake | +0.041 ms | −0.936 ms | +5.307 ms | +2.373 ms | 4.76% |
| 1 | Combined | +0.084 ms | −1.817 ms | +0.855 ms | +3.926 ms | 6.66% |

In pair 0 the producer went from 11.459 to 16.177 ms at p99. In pair 1 it went from 15.258 to 13.441 ms. The slowest regression moved to the far relay. The changing direction and the misses in both single-input modes make it difficult to attribute the differences to either subtree.

Peak RSS rose on all six combined processes. The largest increase was on the near relay in pair 1, from 392.6 to 418.8 MiB. GHC maximum residency also rose by 3.52% to 4.51% across these processes. Cumulative heap allocation ranged from a 2.72% decrease to a 3.54% increase. These measure different things. A useful next test is to compare live heap contents and garbage collection pauses at fixed block heights using the same schedule and block packing.

No new database was required. The [database inventory](readiness/linux-plain/database.json) had the same file groups within each role. The header field adds 34 bytes per block or 34,884 bytes per measured chain. Database sizes also depend on snapshots and trailing blocks.

### Peer synchronization without swap

All [32 fresh peers](readiness/linux-plain/catchup.json) reached the audited tip and active stake root at 1,026 blocks. The last column compares the largest peer RSS in four repetitions of each mode.

| Pair | Link | Baseline median | Combined median | Time change | Peak RSS change |
| --- | --- | ---: | ---: | ---: | ---: |
| 0 | Near | 4.119 s | 4.220 s | +2.46% | +1.45% |
| 0 | Far | 8.802 s | 8.793 s | −0.10% | −6.28% |
| 1 | Near | 4.170 s | 4.137 s | −0.79% | +1.22% |
| 1 | Far | 8.825 s | 8.681 s | −1.63% | −2.04% |

The first near-link comparison exceeded the 1% limit. Four repetitions per mode and link leave substantial uncertainty. The simulated links share one system. They cannot replace the [three-host experiment](#three-host-pilot) or establish a speedup.

### Epoch boundaries and slow blocks

The [trace build](readiness/linux-trace/summary.json) had a prepared stake root at all five combined epoch transitions. Every validator recorded one initial cache miss and 1,025 hits. In the plain build the first combined forge at startup took 2.520 and 3.076 ms. The first forges at the six subsequent boundaries took 0.090 to 0.490 ms.

Summing the marked commitment and preparation intervals per block gave a validation p99 of 0.078 to 0.102 ms across the six traced combined processes. Nine of 6,156 sums reached 1 ms. Six were cold starts. The other three included preparation intervals of 2.527, 16.698 and 11.502 ms. Garbage collection overlapped each for at least 97% of its duration. One forging interval for combining roots also overlapped a collection for 2.169 ms. Overlap alone cannot tell us what triggered a collection.

As an exploratory check we compared blocks with equal heights, epochs, body sizes and identical ranges of the shared payment sequence. This retained 608 and 751 blocks in the two plain pairs. The largest validation p99 increases were 4.845 and 0.321 ms. The subset excludes different blocks in each pair and still has different slot timings. The full comparisons above remain the basis for assessing the limits.

All [600 cold stake constructions](readiness/linux-trace/pools.csv) agreed with Python and the archived 30 mainnet roots. Median time fell from 1.889 ms for a proof tree to 1.724 ms for a streaming root. Median allocated bytes fell from 10,924,792 to 9,341,360. This measures reconstruction from decoded pool rows. The [30-epoch ledger replay](#optimized-linux-replay) used an earlier build. The new private runs use 2,875 epoch 640 pool weights, compressed epochs and synthetic payments. They do not reproduce the size of mainnet ledger state or script execution.

### Recovery

The [short-epoch test](readiness/linux-trace/partial.json) verified 116 blocks across two boundaries with no completed preparation. The [rejection and recovery tests](readiness/linux-plain/scenarios.json) rejected both a missing field and a signed root for the wrong network before adoption. The node restarted from a snapshot and progressed from height 35 to 47. It also switched branches across a boundary after rolling back 17 blocks.

Three [stake-changing forks](readiness/linux-plain/divergence.json) rolled back 55, 73 and 60 blocks. Each removed a 100 ADA payment. Every restart recovered the winning tip and stake root.

### Check the results

The [build record](readiness/linux-builds.json) identifies the binaries, compiler flags for commitment tracing and source revisions. The commands below verify the exports, recompute the summaries and print the exploratory comparisons. Repeating the independent checks against the original block bytes requires a fresh run.

```sh
(cd results/readiness/linux-plain && shasum -a 256 -c SHA256SUMS)
(cd results/readiness/linux-trace && shasum -a 256 -c SHA256SUMS)
python3 readiness/linux_report.py results/readiness/linux-plain
python3 readiness/linux_report.py results/readiness/linux-trace --trace
python3 readiness/linux_tail.py results/readiness/linux-plain
python3 readiness/linux_tail.py results/readiness/linux-trace
```

### Linux comparison design

Keep the [original criteria](#thirty-mainnet-epochs-and-local-relays) for the combined mode. Synchronization time must increase by less than 1%. Forging and validation p99 must each increase by less than 1 ms. Peak RSS must increase by less than 2%. No additional persistent database is allowed. Report each pair and role separately. A single host with delayed local connections cannot establish readiness for deployment.

Use the [four private network rules](#separating-transaction-and-stake-costs) and the same workload. Run baseline, transactions, stake and combined in that order and then in reverse. Run the trace build first. Repeat with a plain build and newly generated credentials. Use the plain build for end-to-end comparisons. Only the trace build can measure individual phases. The two builds each use identical payment bytes across all eight runs. Block leadership and packing can vary. Use the same CPU affinity for both builds. Record the host swap counters and cgroup limits around each trial.

Use the plain build for fresh synchronization. A source can forge empty blocks while its relays stop. Serve exactly the first 1,026 blocks from each baseline and combined chain. Check that no payment was omitted. Replay those bytes from genesis on the source. Require the new peer to recover the audited tip and stake root. Time the interval from the first data on the link through candidate validation at the tip. Run four alternating repetitions per pair and link. Report the median elapsed time and maximum peak RSS across repetitions.

### Repeat the comparison without swap

Use the [build prerequisites](#reproduce-the-three-host-pilot) and the mainnet pool rows from the [historical replay](#reproduce-the-replay). Run in a Linux cgroup with `memory.swap.max` set to zero. Check `lscpu -p=CPU,CORE` and adapt the affinity mask to include one logical CPU per physical core. Use an empty private work directory. Keep the node databases until the audits finish. The work directory contains private test credentials.

```sh
set -eu
work=$(mktemp -d)
cli=$(command -v cardano-cli)
out="$work/results"
mkdir "$out"
cp results/readiness/0-on.csv "$out/"
trace="$out/linux-trace"
plain="$out/linux-plain"
bash devnet/build.sh "$work/trace" trace
(cd "$work/trace" && cabal build exe:commitment-pair)
bench=$(cd "$work/trace" && cabal list-bin exe:commitment-pair)
taskset -c 0-11 python3 readiness/linux_trial.py "$work/trace/honest" "$cli" \
  results/readiness "$trace" "$work/lab" --trace
taskset -c 0-11 python3 readiness/pool_cost.py "$bench" "$data/measure/0-on.pools" \
  "$out/0-on.csv" "$trace/pools.csv"
python3 readiness/partial_epoch.py "$work/trace/honest" "$cli" results/readiness "$trace/partial.json"
python3 readiness/linux_report.py "$trace" --trace --write

bash devnet/build.sh "$work/plain" precompute
taskset -c 0-11 python3 readiness/linux_trial.py "$work/plain/honest" "$cli" \
  results/readiness "$plain" "$work/lab2"
python3 readiness/linux_report.py "$plain" --write
python3 devnet/scenarios.py "$work/plain/honest" "$cli" "$(command -v cardano-node)" \
  "$work/plain/incompatible" "$plain"
python3 readiness/divergence.py "$work/plain/honest" "$cli" "$plain"
```

[Back to the experiment index](#experiment-index)

## Fixed block schedule and compact cache

In the [live Linux trial](#stake-preparation-on-linux) the baseline and combined producers saw the same payments. They often packed those payments into different blocks. The producers also won different slots. A slow block in one run could have no equivalent in the other. To estimate the cost of commitments we first need to measure how much the same baseline varies across runs.

**The compact cache reduced extra live memory by 88% at the final checkpoint. The prototype still missed the original limits for peak RSS, validation and synchronization in some comparisons.**

Both builds reproduced the same signed chains across 170 measured runs. Each process forged and adopted 1,026 blocks containing all 8,919 synthetic payments. All four modes had identical body hashes and active stake weights. Each enabled header added 34 bytes. The ordinary private node replayed 16 prefixes per build. An independent Python calculation matched the header fields using the payments and the pool weights reported by that node.

The [longer synchronization trial](#longer-chains-on-simulated-links) repeats the comparison over 8,194 blocks and measures intermediate progress on both links.

### Memory

The [original build](readiness/schedule/summary.json) stored the last pool key and the intermediate hashes as byte strings. Rollback history keeps hundreds of partial computations reachable. A 32-byte hash can keep an entire pinned allocation block live. The [compact build](readiness/compact/summary.json) stores the retained values in short byte strings that can move during garbage collection. It preserves the hashing rules, header format and snapshot encoding.

The table reports paired changes from the commitments-disabled baseline. Peak resident memory (RSS) is the high-water mark of the whole process. The last two columns show additional live heap bytes after a forced major collection at block 1,026 in separate profiling runs.

| Comparison | Original median peak RSS | Compact median peak RSS | Original extra live bytes | Compact extra live bytes |
| --- | ---: | ---: | ---: | ---: |
| Repeated baseline | +0.06% | +0.27% | −10,240 | −2,804 |
| Transactions | +0.25% | +0.34% | 192,724 | 156,488 |
| Stake | +2.36% | +0.98% | 2,357,336 | 157,324 |
| Combined | +2.52% | +1.35% | 2,475,512 | 294,748 |

Peak RSS exceeded the 2% limit in nine of ten combined comparisons before the change and one of ten after it. The largest increases were 4.88% and 2.13%. The [measurements at all eleven heights](readiness/compact/comparison.json) show the memory reduction throughout the run. The largest sampled total for constructors named directly by the commitment modules was under 45 KB in both builds. These constructor counts exclude referenced arrays and unused space in the allocator. The paired experiment supports the pinned memory explanation but does not directly measure which objects share a page.

The smaller retained state has a cost. For a cold streaming root from decoded pool rows the median time rose from 1.678 to 1.800 ms. Cumulative allocation rose from 9.34 to 9.88 MB per root. All 1,200 measurements across two implementations, two builds and 30 archived mainnet epochs agreed with the replay roots. In the scheduled combined runs total heap allocation over baseline rose from 1.62% to 1.65%. Peak memory and cumulative allocation answer different questions.

### Validation and forging

The [separate interleaved trial](readiness/validation/summary.json) collected all 51,300 validation intervals. Each entry gives the median difference in p99 across ten pairs and the largest increase in parentheses. The final column reports the corresponding peak RSS changes. Validation runs from the start of the ledger push to the valid candidate event for the same block. The earlier timing trials measure the wider interval through ChainDB adoption.

| Comparison | Forging p99 | Validation p99 | Peak RSS |
| --- | ---: | ---: | ---: |
| Repeated original baseline | +0.010 (+0.059) ms | −0.340 (+0.518) ms | +0.08% (+2.96%) |
| Original combined | +0.107 (+0.128) ms | +0.179 (+0.765) ms | +2.08% (+3.27%) |
| Compact combined | +0.084 (+0.131) ms | +0.740 (+1.216) ms | +0.53% (+1.42%) |
| Compact baseline versus original baseline | +0.007 (+0.092) ms | −0.245 (+0.936) ms | +0.07% (+1.28%) |

The compact build exceeded the 1 ms validation limit in two of ten comparisons. Both baseline comparisons also varied considerably. The data do not establish how much of the change in validation latency came from the new representation. The interleaved run includes additional trace work and is reported separately from the earlier memory results.

### Cold synchronization and recovery

All 72 fresh peers recovered the expected tip and stake root. The table gives the median of the six paired time changes per simulated link. The range shows how far apart two runs of the identical baseline could be. Each link was limited to 100 Mbit/s.

| Build | Round trip | Repeated baseline range | Combined median | Combined range |
| --- | ---: | ---: | ---: | ---: |
| Original | 90.84 ms | −4.59% to +5.11% | +1.40% | −0.39% to +4.79% |
| Original | 209.39 ms | −1.52% to +10.10% | +1.75% | −3.34% to +3.52% |
| Compact | 90.84 ms | −3.52% to +2.29% | −0.01% | −3.87% to +3.03% |
| Compact | 209.39 ms | −4.74% to +3.40% | +3.25% | −0.50% to +7.42% |

The [previous Linux report](#stake-preparation-on-linux) compared the two median times directly. Using that statistic on the compact runs gives +0.79% and +2.72%. The longer link missed the 1% target under both summaries. Even identical baselines varied by more than the target. A longer chain would help separate connection setup and scheduling effects from the cost per block. Four epochs on a private chain with accelerated slots cannot resolve a sub-percent mainnet effect.

The compact node [rejected both invalid headers](readiness/validation/scenarios.json) before adoption. It resumed from a snapshot and switched chains across an epoch boundary with a 19-block rollback. Three [stake-changing forks](readiness/validation/divergence.json) rolled back 68, 71 and 64 blocks. Each removed a 100 ADA payment. The node recovered the winning tip and active stake root after each restart.

### Check the exports

The [original design](https://github.com/jtranq/cardano-consensus-commitments/blob/af3e4da/SCHEDULE.md), [cache comparison](https://github.com/jtranq/cardano-consensus-commitments/blob/398265b/SCHEDULE.md) and [validation protocol](https://github.com/jtranq/cardano-consensus-commitments/blob/22ef4fb/SCHEDULE.md) describe the three stages. One Ryzen 9 7900 host ran the jobs under Linux with one logical CPU per physical core and a 119.95 GiB memory limit. No measured run recorded swap traffic or CPU quota throttling. The fixture uses mainnet pool weights and synthetic payments. The 30-epoch [mainnet ledger replay](#optimized-linux-replay) used an earlier build. This trial used simulated links on a single host. The compact build still needs a full mainnet replay and a live multi-host trial.

The exports share one copy of the signed headers, synthetic transactions and stake vectors under `schedule`. The checker verifies payment signatures, header linkage, matched block body hashes, commitment values and measured endpoints. It relies on the node for KES and ledger validation. Repeating that validation requires rerunning the trial. The [peer digests](readiness/validation/peers.sha256) identify the stock and wrong-network fixtures used for rejection tests.

```sh
base=results/readiness
for d in schedule compact validation
do
  (cd "$base/$d" && shasum -a 256 -c SHA256SUMS)
done
python3 readiness/scheduled_memory.py "$base/schedule" "$base/compact"
python3 readiness/scheduled_validation.py "$base/schedule" "$base/validation"
```

### Fixed schedule design

Use the existing private Conway rules for baseline, transaction only, stake only and combined. Include a second baseline called `repeat` that runs the same executable on the same fixture as `off`. Compare each mode to `off` within the same round. Keep the full [acceptance criteria](#thirty-mainnet-epochs-and-local-relays) unchanged.

Forge 1,026 signed blocks at intervals of 42 slots starting at slot zero. Use the 8,919 synthetic payments from the [existing workload](#private-network-design). Include one empty block before and after the 1,024 batches. Keep the 2,875 pool weights, 14,000-slot epochs and security parameter of 700. Set the private genesis active slot coefficient to one so the signing pool can forge at every scheduled slot. This is a laboratory setting. The effort of winning slots on a live network is outside this measurement.

The database synthesizer validates the scheduled payments through the mempool ledger interface. It calls the existing block forger and waits for ChainDB to adopt each block. Reject a missed slot, failed adoption or change to the ordered payments. Require the same body hashes and active stake weights in every mode. Require repeated runs within a mode to reproduce the same header bytes. The header chains across modes differ because the field and network magic differ.

Run ten rounds of five fresh processes. Each mode appears twice at each position and follows every other mode twice. Measure the time from entry into block forging to evaluation of the signed header hash. Measure the interval from that point through synchronous ChainDB adoption separately. Adoption includes queuing, validation and storage work. It differs from the live validation trace interval. Record per-process peak RSS, heap allocation and maximum residency. Use nearest-rank p99 within a run. Report the full range and median of paired differences. Whole-process elapsed time includes transaction validation and setup.

Run two further rounds with a major collection after every 100 blocks and at the tip. Measure live bytes and heap capacity at the same heights. Capture GHC heap profiles by closure type. Exclude these runs from latency comparisons. Both the forced collections and profiling change the workload.

Independently replay the end of every epoch present in each chain through an ordinary private node. Check the header roots in Python. For fresh peer synchronization use all six orders of the two baselines and combined mode on each simulated link. This tests cold catch-up against the same body sequence in every run. Report paired differences and compare with baseline variability.

A single shared machine and synthetic payments cannot establish mainnet readiness. An additional multi-host trial depends on resolving the controlled regressions first.

### Reproduce the fixed schedule

Use the [Linux prerequisites](#reproduce-the-three-host-pilot) and a cgroup with swap disabled. The [synthesizer commit](https://github.com/jtranq/ouroboros-consensus/commit/7a0b2e4e9ed71fe8735bd93f93911220ebabf558) extends the offline tool only. Use a short private temporary path for the node sockets. Select one logical CPU per physical core with `lscpu -p=CPU,CORE` and adapt the mask as needed.

```sh
set -eu
build="$PWD/.work/schedule-build"
lab=$(mktemp -d /tmp/cc-fixed-XXXXXXXX)
out="$lab/results/schedule"
mkdir "$lab/results"
cp results/readiness/weights.json "$lab/results/"
bash devnet/build.sh "$build" schedule
taskset -c 0-11 python3 readiness/scheduled.py "$build/scheduled" "$build/honest" \
  "$(command -v cardano-cli)" results/readiness "$lab/work" "$out"
python3 readiness/scheduled_report.py "$out" --write
python3 readiness/scheduled_report.py "$out"
```

### Compact cache comparison

The first local rehearsal found higher live memory after a full collection in the stake modes. The [candidate](https://github.com/jtranq/cardano-ledger/commit/ae4749768069cc88c9f10798fd8e04d6c91cdc58) retains the last pool key and intermediate hashes as short byte strings. This tests whether the small values retained by rollback history keep larger pinned allocations alive. It leaves the leaf encoding, tree construction and signed commitment unchanged.

Repeat the full design on the same host using the original private credentials, genesis files and payments. Require identical signed header sequences for corresponding modes. Use the median difference in live bytes from the baseline at each forced collection as a diagnostic. Assess peak process RSS in the runs without profiling. For the cold root comparison use the 30 mainnet distributions in `$data/measure/0-on.pools` from the [historical replay](#reproduce-the-replay). Run both builds sequentially. Host conditions may drift between builds.

```sh
compact="$PWD/.work/compact-build"
candidate="$lab/results/compact"
data="$PWD/.work/mainnet"
bash devnet/build.sh "$compact" compact
taskset -c 0-11 python3 readiness/scheduled.py "$compact/scheduled" "$compact/honest" \
  "$(command -v cardano-cli)" results/readiness "$lab/work2" "$candidate" --reuse "$lab/work"
for f in "$out"/*.cbor.gz
do
  cmp "$f" "$candidate/$(basename "$f")"
done
python3 readiness/scheduled_report.py "$candidate" --inputs "$out" --write
cp results/readiness/0-on.csv "$lab/results/"
for b in "$build" "$compact"
do
  target="$out"
  if [ "$b" = "$compact" ]
  then
    target="$candidate"
  fi
  (cd "$b" && cabal build exe:commitment-pair)
  bench=$(cd "$b" && cabal list-bin exe:commitment-pair)
  taskset -c 0-11 python3 readiness/pool_cost.py "$bench" "$data/measure/0-on.pools" \
    results/readiness/0-on.csv "$target/pools.csv"
done
python3 readiness/scheduled_memory.py "$out" "$candidate" --write
```

### Interleaved validation measurements

In a separate timing run the [ChainDB tracer](https://github.com/jtranq/ouroboros-consensus/commit/13d4c632864fe207f94de1d3dc4bac398cf03837) records the time between starting a ledger push and accepting the candidate with the same slot and hash. It rejects overlapping or mismatched events. Require one interval within the adoption window of every scheduled block. Use the same ten-round balanced order with five labels. Run the original baseline twice, original combined, compact baseline and compact combined. Compare each combined run with the baseline from its own executable. The two original baseline runs estimate variability. Comparing baselines across executables also checks for unrelated differences between builds.

```sh
old="$PWD/.work/validate-original"
new="$PWD/.work/validate-compact"
bash devnet/build.sh "$old" validate-original
bash devnet/build.sh "$new" validate-compact
taskset -c 0-11 python3 readiness/scheduled_validation.py "$out" "$lab/results/validation" \
  --run "$old/scheduled" "$new/scheduled" "$lab/work"
```

For the recovery cases use the stock Cardano node 11.2.4 and the wrong-network fixture from the [precompute build](#reproduce-stake-preparation).

```sh
plain="$PWD/.work/plain"
bash devnet/build.sh "$plain" precompute
python3 devnet/scenarios.py "$compact/honest" "$(command -v cardano-cli)" "$(command -v cardano-node)" \
  "$plain/incompatible" "$lab/results/validation"
python3 readiness/divergence.py "$compact/honest" "$(command -v cardano-cli)" "$lab/results/validation"
```

[Back to the experiment index](#experiment-index)

## Longer chains on simulated links

In the [fixed schedule trial](#fixed-block-schedule-and-compact-cache) two fresh peers running the same software differed by up to 10% in the time they took to sync the same 1,026 blocks. We tested whether a longer chain would reduce that variation enough to measure a 1% difference.

**Extending the chain to 8,194 blocks did not establish synchronization overhead below 1%.** On the shorter link the measured increase was 1.63%. On the longer link it was 0.62%. Comparing with the average of the two identical baselines changed those estimates to 0.30% and 1.40%. The result on each link depends on which control we use.

The [Linux repeat](#synchronization-on-separate-linux-cores) used separate CPU cores and disabled swap. Both links had median increases below 1% with either choice of baseline. The longer link still showed substantial variation.

### Simulated link results

We published the [comparison method](https://github.com/jtranq/cardano-consensus-commitments/blob/9cf8898d658dc7b35b7e69b2f02c70e381b62b57/LONG-SYNC.md) before starting the peers. Each row below covers six rounds. For each round we divided the time difference by the first designated baseline's time. The primary result is the median of those percentages. The last column uses the mean baseline time within each round as a sensitivity check.

| Simulated round trip | Repeat baseline, median (range) | Both commitments, median (range) | Both commitments vs mean baseline |
| --- | ---: | ---: | ---: |
| 90.84 ms | +1.49% (−0.54% to +5.87%) | +1.63% (−1.52% to +2.37%) | +0.30% |
| 209.39 ms | +0.72% (−4.48% to +2.92%) | +0.62% (−0.09% to +3.85%) | +1.40% |

![Individual paired changes for the two links at each checkpoint](readiness/long-sync/paired.svg)

The dark ticks show medians. The dashed line marks the proposed limit. See the [36 peer measurements](readiness/long-sync/runs.json) and [paired comparisons](readiness/long-sync/summary.json).

On the 209.39 ms link the median absolute difference between the two identical baselines fell from 2.45% at 1,026 blocks to 1.02% at 4,098 blocks and 0.99% at 8,194 blocks. On the 90.84 ms link it rose from 0.29% to 0.68% and then 1.49%. Removing the first 1,026 blocks left median increases of 2.24% and 1.14% for the shorter and longer links respectively. The remaining variation cannot be explained by connection setup alone.

The traffic measurement was more consistent. Adding 34 bytes to each signed header grew the header sequence by 278,596 bytes. The proxy counted both directions over the lifetime of each connection. Median additional traffic was 559,454 bytes on the shorter link and 557,758 bytes on the longer one. Every paired increase fell between 0.69% and 0.71%. The proxy did not classify messages by protocol, so the byte counts alone cannot tell us how much each protocol contributed to elapsed time.

### Coverage and limitations

All 36 fresh peers reached the expected tip and active stake root. We recorded 294,984 candidate timestamps with no missing blocks. An independent Python implementation verified the payment signatures and reconstructed the body hashes of both chains. It also reproduced all 8,194 commitments using pool weights queried from the node at the end of each of the 25 private epochs. The signed bodies measured 65.06 MB against a sampled demand of 65.27 MB.

The first attempt to replay each epoch prefix used a single volatile file. A local query failed and the node timed out during shutdown. We repeated the audit with complete chunks in the immutable store. All prefixes passed before timing began. No timed peers were discarded.

This experiment ran on one Apple M5 with 16 GB of memory. The host recorded swap reads in all 36 peer runs and swap writes in five. Those counts cover the entire machine. The proxy sometimes delivered data late by up to 78.1 ms. These observations could affect the timings. They do not establish a cause. The chain used private Conway rules, accelerated slots and payment transactions. The [30-epoch mainnet replay](#optimized-linux-replay) used an earlier build.

The next measurement should repeat these controls on a dedicated Linux host with swap disabled and separate CPU cores for the two sources, the peer and the proxy. Record queue delays and node garbage collection against the block timestamps. A repeatable difference between identical baselines would warrant fixing the measurement setup before another multi-host trial.

### Longer chain design

Use the compact stake cache and keep the [acceptance criteria](#thirty-mainnet-epochs-and-local-relays) unchanged. Draw 8,192 block demands from the same 30 consecutive mainnet epochs using the existing stratified sampler. Match their transaction counts with 71,511 synthetic signed payments. Approximate their body sizes with metadata. Bracket these batches with two empty blocks. The two chains must have the same body hashes, slots and payment sequence. Require matching active stake at the tip and check the signed commitments against an independent calculation.

Use a single machine. Hold the two frozen sources open after loading their respective chains from block files. Start one fresh peer at a time with an empty database. Allow no snapshot transfers. Use the same two simulated round trips of 90.84 and 209.39 ms with the same jitter and 100 Mbit/s cap. Run all six permutations of baseline, identical baseline and combined commitments on each link. Alternate which link runs first each round. Retain every completed measurement and report host swap activity.

Keep the original timing window from the first read on the link through the peer's valid candidate event for the final block. Compare each run with the baseline in its own round on its own link. Use the median of these six paired percentage changes as the primary estimate on each link. Report the full range and the repeated baseline by the same method. Also compare the combined run to the mean of the two controls in its round to check sensitivity to the choice of baseline.

Measure progress at 1,026 and 4,098 blocks within the same catch-up. Report elapsed time after the first 1,026 blocks separately to check the influence of startup. These checkpoints share a connection and a workload. They are correlated and cannot be counted as additional trials. Compare median absolute differences between the two baseline runs across distances. A small median alone cannot establish a sub-percent effect if baseline variability remains large.

This is a test of measurement precision. A shared host, simulated links and synthetic payments limit what it can establish about live network performance.

### Reproduce the longer chains

Use the [private network prerequisites](#reproduce-the-three-host-pilot). This trial uses the [validation synthesizer](https://github.com/jtranq/ouroboros-consensus/commit/13d4c632864fe207f94de1d3dc4bac398cf03837) and the [compact cache](https://github.com/jtranq/cardano-ledger/commit/ae4749768069cc88c9f10798fd8e04d6c91cdc58). The node uses the normal tracing configuration. The extra validation tracer runs only during offline block synthesis.

The verifier reads exported payments, headers, pool weights, relative validation timestamps and peer measurements. It checks payment signatures, rebuilds the four Conway body components from the original bytes and verifies the body hashes in each chain. It checks each commitment using the active weights reported by a node replaying the corresponding prefix. KES and ledger validation require the node. No signing keys are published.

```sh
out=results/readiness/long-sync
(cd "$out" && shasum -a 256 -c SHA256SUMS)
python3 readiness/long_sync_report.py "$out"
```

For a new run use an empty build directory and a short path for private node sockets. The build script prepares the pinned sources and synthesizer. Build the full node in the same project. On a Mac with a separate Cardano libsodium archive set `VRF_ARCHIVE` to its absolute path. Run the following commands in Bash.

```sh
set -eu
build="$PWD/.work/long-build"
bash devnet/build.sh "$build" validate-compact
(
  cd "$build"
  opts=(--enable-optimization=1 --disable-benchmarks --disable-documentation
        --disable-library-profiling --disable-executable-profiling)
  if [[ -n ${VRF_ARCHIVE:-} ]]
  then
    opts+=("--ghc-option=-optl$VRF_ARCHIVE")
  fi
  cabal build exe:cardano-node "${opts[@]}"
  cp "$(cabal list-bin exe:cardano-node "${opts[@]}")" honest
)
lab=$(mktemp -d /tmp/cc-long-XXXXXXXX)
mkdir "$lab/fixture"
cp results/readiness/weights.json "$lab/fixture/"
cp results/readiness/long-sync/traffic.csv "$lab/fixture/"
cp results/readiness/weights.json "$lab/"
python3 readiness/long_sync.py "$build/scheduled" "$build/honest" \
  "$(command -v cardano-cli)" "$lab/fixture" "$lab/work" "$lab/output"
python3 readiness/long_sync_report.py "$lab/output" --write
python3 readiness/long_sync_report.py "$lab/output"
```

To regenerate the demand sample from the [archived mainnet data](#reproduce-the-replay) use the following commands. New private credentials change the block hashes between experiments.

```sh
python3 readiness/traffic.py "$data" "$data/measure/0-on.pools" "$lab/sample" --blocks 8192
cmp "$lab/sample/traffic.csv" results/readiness/long-sync/traffic.csv
cmp "$lab/sample/weights.json" results/readiness/weights.json
```

[Back to the experiment index](#experiment-index)

## Synchronization on separate Linux cores

In the [Mac trial](#longer-chains-on-simulated-links) the estimated overhead on the 90.84 ms link changed from 1.63% to 0.30% when we used the mean of the two identical controls. The host read from swap during every run. This repeat asks whether the comparison is stable with swap disabled and each process assigned to separate physical cores.

See the [longer three-host trial](#longer-trials-across-three-hosts) for the compact implementation on two real network routes.

**Median synchronization overhead was below 1% on both simulated links.** The [specified comparison](https://github.com/jtranq/cardano-consensus-commitments/blob/2d922cb758f37dd970f9cacd054b3b62d813e5d0/SYNC-LINUX.md) gave +0.05% on the shorter link and +0.76% on the longer one. Both estimates also stayed below 1% when we used the mean of the two baselines. Four of twelve individual comparisons exceeded 1%. On the longer link the two identical baselines differed by about as much as the proposed limit.

### Synchronization on Linux

Each row covers six rounds of three fresh peers. We computed each change within a round before taking the median. The baseline difference column gives the median absolute percentage difference between two runs of the same disabled node.

| Round trip | Baseline difference | Commitments vs designated baseline | Range | Commitments vs mean baseline |
| --- | ---: | ---: | ---: | ---: |
| 90.84 ms | 0.216% | +0.053% | −0.85% to +1.97% | −0.031% |
| 209.39 ms | 0.995% | +0.761% | −1.56% to +2.30% | +0.005% |

![Changes in synchronization time by round, link and checkpoint](readiness/linux-sync/paired.svg)

The dark ticks mark medians. The dashed line marks the 1% limit. The comparisons at 1,026 and 4,098 blocks are intermediate observations on the same 36 connections. See the [paired changes](readiness/linux-sync/summary.json) and [per-peer measurements](readiness/linux-sync/runs.json).

On the shorter link the typical gap between identical baselines fell from 1.487% on the Mac to 0.216% on Linux. On the longer link it barely changed, from 0.988% to 0.995%. Three of the six longer-link comparisons exceeded 1%, including one at +2.30%. Excluding the first 1,026 blocks gave median increases of 0.42% and 0.20% on the shorter and longer links respectively. We retained the full interval as the primary measure.

### Operator costs

The table shows additional costs for the receiving peer over 8,194 blocks. The proxy counted bytes in both directions. Resource counters cover the whole peer process including startup and shutdown. The synchronization criterion measures elapsed time, which includes waiting for network data.

| Round trip | Traffic | CPU time | Time in garbage collection | Peak RSS |
| --- | ---: | ---: | ---: | ---: |
| 90.84 ms | +0.56 MB (+0.70%) | +0.268 s (+1.23%) | +0.043 s | +1.67% |
| 209.39 ms | +0.56 MB (+0.70%) | +0.294 s (+1.18%) | +0.041 s | +0.86% |

Four of twelve peak memory comparisons exceeded 2%, with a maximum of +3.48%. Three of twelve repeated baseline comparisons also exceeded 2%. These measurements cannot establish a reliable memory bound. The time reported for garbage collection comes from the runtime at shutdown. It cannot identify the cause of an individual slow block.

### Checks and interpretation

The independent verifier checked all 71,511 payment signatures and reconstructed the hashes of both chains' block bodies. It reproduced all 8,194 signed commitments using active pool weights obtained from 25 private epoch replays. The ordered block slots and body sizes matched the Mac trial exactly. All 36 fresh peers reached the expected tip and stake root. All 294,984 block timestamps were present.

The [host records](readiness/linux-sync/environment.json) and 72 observations around the peer runs showed no swap activity or CPU quota throttling. Maximum proxy lateness fell from 78.1 ms on the Mac to 3.16 ms on Linux. We cannot isolate the contribution of core placement from the other changes between hosts.

The Linux repeat gives more consistent median results across the two baseline choices. Six rounds per link leave substantial uncertainty about a sub-percent effect. More independent rounds on the longer link would help establish how precisely we can measure that effect. The compact build still needs a 30-epoch mainnet replay and a live multi-host trial. This experiment did not measure live forging, relay validation or mainnet script execution. The [acceptance criteria](#thirty-mainnet-epochs-and-local-relays) remain unchanged.

### CPU and swap controls

Repeat the [published method](#longer-chain-design) on Linux. Keep the [acceptance criteria](#thirty-mainnet-epochs-and-local-relays) unchanged. The primary estimate is the median of six paired percentage differences in elapsed time relative to the designated baseline on each link. Report the entire range. Also report the median absolute difference between the two identical controls and the result using their mean as the baseline. The threshold for additional synchronization time remains strictly below 1%.

Use the same software revisions, 8,192 sampled block demands, 71,511 private payments, 2,875 initial pool weights, slot schedule and two empty blocks. Generate fresh private credentials. Compare the ordered block body sizes and slots across hosts. The signed header hashes will differ across hosts. Within each trial the two modes must have identical body hashes. Independently check every signed body and commitment. Require each fresh peer to reproduce the expected tip and active stake root.

Keep the two sources open. Run one fresh peer at a time through the same 100 Mbit/s simulated links with the same jitter settings. Use all six orders of baseline, repeated baseline and combined commitments on both links. Record progress at 1,026, 4,098 and 8,194 blocks. Record the interval after 1,026 blocks separately. Keep the original interval from the first proxy read to validation of the last block as the primary measurement. Include all 36 peers.

Use the full advertised allocation on a single Ryzen 9 9950X host. Assign CPU IDs 1 and 2 to the baseline source, 3 and 4 to the enabled source, 9 and 10 to the fresh peer, 11 to the proxy thread and 13 to the driver. Check for shared physical cores using the package and core IDs. The nodes each have two GHC capabilities and a 512 MiB heap limit. Check their thread affinity at startup and before shutdown. Record cgroup counters before and after each peer and check that no swap traffic or CPU quota throttling occurred. Record whole-process CPU and garbage collection times after shutdown using the existing runtime reports.

Affinity limits where these processes run. It does not exclude host services, interrupts or other activity on the same cores. This is one machine with simulated links. Hardware, operating system and scheduling all change relative to the Mac trial. The comparison cannot attribute a difference to any one of them.

### Reproduce the Linux synchronization trial

Use the [long chain build instructions](#reproduce-the-longer-chains) through the step that creates the fixture. The Linux run used Ubuntu 24.04, GHC 9.6.7, Cabal 3.12.1.0 and the [native libraries](#build-and-acquire-the-fixture). Install the Ubuntu packages `liburing-dev`, `libsnappy-dev`, `protobuf-compiler` and `util-linux` as well. The pinned build includes the protocol and commitment tests.

Use a Linux cgroup v2 allocation with `memory.swap.max` set to `0`. Check `lscpu -p=CPU,CORE,SOCKET` and the CPU mask allowed for your process. Change the eight CPU IDs below to select one hardware thread from each of eight different physical cores. The arguments select the baseline source, enabled source and receiving peer in pairs followed by one CPU each for the proxy and driver. Start in a fresh private directory and keep the temporary signing credentials out of the exports.

```sh
python3 readiness/long_sync.py "$build/scheduled" "$build/honest" \
  "$(command -v cardano-cli)" "$lab/fixture" "$lab/work" "$lab/linux-sync" \
  --linux-cpus 1 2 3 4 9 10 11 13
python3 readiness/long_sync_report.py "$lab/linux-sync" --write
python3 readiness/long_sync_report.py "$lab/linux-sync"
```

To verify the published results without a node, install the [Python dependencies](#reproduce-the-replay) and run the following commands from the repository root.

```sh
out=results/readiness/linux-sync
(cd "$out" && sha256sum -c SHA256SUMS)
python3 readiness/long_sync_report.py "$out"
```

[Back to the experiment index](#experiment-index)

## Longer trials across three hosts

A fresh peer in the [single-host trial](#synchronization-on-separate-linux-cores) took a median 0.76% longer to synchronize over the slower simulated link. Two runs of the disabled node differed by 0.995% on that link. Can we distinguish the cost of the commitments from ordinary variation on a real network? The [earlier live test](#three-host-pilot) also found unusually slow blocks around epoch changes. We repeated it with the compact implementation and twice as many slots.

### Fixed-chain results

**The Japan comparison missed the 1% synchronization target.** In the [specified comparison](https://github.com/jtranq/cardano-consensus-commitments/blob/f6c13f3/WAN-LONG.md) the median paired change was +5.76% in Japan and −0.03% in the UK. The median absolute gap between identical baselines exceeded 1% on both routes. This experiment cannot isolate how much of the difference came from the commitments.

The source in Virginia used a Ryzen 9 5900XT. Peers in the UK and Japan used a Ryzen 7 5800X and Ryzen 9 9950X3D respectively. The node and CLI hashes matched the previous Linux trial. Round trips below are medians of the fastest of nine probes before each completed attempt.

| Receiver | Round trip | Baseline gap | Enabled vs baseline | Range | Enabled vs mean of controls |
| --- | ---: | ---: | ---: | ---: | ---: |
| UK | 86.0 ms | 1.34% | −0.03% | −0.94% to +1.77% | +0.01% |
| Japan | 186.9 ms | 2.78% | +5.76% | −4.33% to +23.82% | +5.52% |

![All completed comparisons at each checkpoint](readiness/wan-long-sync/paired.svg)

One of the 36 scheduled peers required a retry. The first enabled attempt at index 17 in Japan did not report validation of the tip within the 240-second wait. Its temporary log was deleted on shutdown so the cause is unknown. We changed the failure handler to retain logs on any subsequent timeout. The retry at the same position completed in 61.85 seconds. The table and chart describe the 36 completions out of [37 attempts](readiness/wan-long-sync/attempts.json). Excluding the entire round with the timeout raises the Japan estimate to +9.43%. This sensitivity check was added after the timeout.

Five of twelve completed pairs exceeded 1%. In the slowest relative comparison in Japan the enabled peer took 84.6 seconds against 68.3 seconds for the control. Its process used about one additional CPU second. The two identical controls in another round took 79.3 and 67.8 seconds. The receiver, route and SSH transport can all affect the elapsed time. We did not instrument transport retransmissions.

#### Peer costs

| Receiver | Traffic | CPU time | Time in garbage collection | Peak RSS | Largest peak RSS increase |
| --- | ---: | ---: | ---: | ---: | ---: |
| UK | +0.70% | −0.109 s | −0.153 s | −0.64% | +1.93% |
| Japan | +0.70% | +0.478 s | +0.075 s | −1.23% | +0.87% |

These are medians of paired changes except for the final column. Each header grew by 34 bytes. Both routes carried about 0.56 MB more application traffic over 8,194 blocks counting both directions. The proxy excludes SSH framing. All twelve completed comparisons stayed below the memory limit for receiving peers. The benchmark allocations had zero swap use and no CPU throttling. Host counters recorded 84 pages read from swap during 15 peer intervals and no pages written. The [summary](readiness/wan-long-sync/summary.json) also includes host activity between peers.

All 36 completed peers reproduced the source tip and active stake root. The [peer records](readiness/wan-long-sync/runs.json) have all 294,984 candidate timestamps in the accompanying compressed files. The independent checker reconstructed all 8,194 commitments and both chains' body hashes from 71,511 signed payments and 25 sets of pool weights.

### Live results

**Forging stayed within the proposed limit in the one completed planned pair. Validation and peak memory exceeded their limits on some nodes. The second planned pair failed the convergence check.** Both enabled networks converged. Python reproduced all 4,414 signed commitments on their adopted chains. No node needed an additional persistent database.

The [30-epoch mainnet replay](#optimized-linux-replay) measured an earlier implementation on historical blocks. This trial used the compact implementation on a private network. It exercised signing, block transfer, verification, competing forks and observer restarts. The two experiments together do not establish that the compact implementation meets the targets at mainnet scale.

#### Convergence and recovery

Each run used all 17,865 signed payments and reached the eighth private epoch. The table gives the adopted chain length and time for the observer in the UK to recover from Virginia. The [results](readiness/wan-long/summary.json) keep the extra control separate.

| Run in execution order | Blocks | Final tips agreed | Resume (s) | Two cold starts (s) |
| --- | ---: | --- | ---: | ---: |
| Control 0 | 2,227 | Yes | 8.45 | 12.20, 12.07 |
| Enabled 0 | 2,180 | Yes | 8.41 | 13.31, 11.97 |
| Enabled 1 | 2,234 | Yes | 9.15 | 12.26, 13.11 |
| Control 1 | 2,281 | No | See diagnostic | See diagnostic |
| Additional control | 2,098 | Yes | 8.15 | 11.39, 11.85 |

In control 1 the three relays agreed through 2,280 blocks. Virginia and the UK then selected an empty block at slot 29,991. Japan selected an empty block at slot 29,998 with the same parent. All sites reported the same active stake. The observer recovered Virginia's tip three times. The verifier rejected the run because the final tips differed. We preserved [both headers and all site exports](readiness/wan-long/1-off-divergent.json.gz). No further blocks were forged to resolve the tie. This test does not show whether the next block would have resolved it.

We ran an extra control after this failure. Its comparison to enabled 1 is supplementary. The original second pair remains incomplete. We kept a short rehearsal separate. One monitoring connection timed out during enabled 0. The remote workers finished that run and we verified the transferred exports before starting enabled 1.

#### Latency and memory

The table gives enabled minus control p99 in milliseconds by site. The proposed limit is strictly less than +1 ms for each role. The first three rows are the planned pair. The last three use the extra control.

| Comparison | Site | Forging | Producer validation | Relay validation |
| --- | --- | ---: | ---: | ---: |
| Pair 0 | Virginia | +0.209 | +3.398 | −1.643 |
| Pair 0 | UK | +0.867 | +0.688 | +21.303 |
| Pair 0 | Japan | +0.032 | −2.116 | −1.033 |
| Supplementary | Virginia | +0.057 | −0.055 | +0.408 |
| Supplementary | UK | −0.238 | −3.030 | +1.878 |
| Supplementary | Japan | +0.030 | +1.591 | −2.258 |

The UK relay's validation p99 rose from 46.163 to 67.466 ms in pair 0. Its median rose from 1.396 to 1.435 ms. The much smaller p99 difference in the supplementary comparison limits what we can attribute to the new field. Leadership, block packing and forks varied across runs. The four converged runs had 48,251 paired validation intervals. Another 4,183 of 52,434 possible intervals lacked a matching event and were excluded. Batching may affect this sample. The [validation follow-up](#validation-during-competing-forks) examines branch switches and the timing of reward calculations.

All 12,240 forge intervals in the converged runs were present. Of the six initial local forges with commitments enabled, five took over 1 ms. The slowest took 6.90 ms. The first local forge in each subsequent private epoch took under 1 ms on all three enabled producers in both runs. The primary p99 includes initial forges and losing forks.

In pair 0 the largest increase in peak RSS among producers and relays was 0.89%. The two fresh UK observers rose from 332.9 to 359.4 MiB (+7.96%) and from 342.6 to 355.4 MiB (+3.74%). The resumed observer increased by 0.60%. No role exceeded +2% in the supplementary comparison. Live chains differed in height. The [fixed-chain experiment](#fixed-chain-results) remains the primary synchronization comparison.

#### Network and storage

In the four converged networks the fastest round trip of each probe series ranged from 85 to 256 ms. The estimated median time between forging and a remote relay's validation ranged from 278 to 806 ms by route and run. Route p99 ranged from 0.54 to 1.78 seconds. These estimates include block retrieval and validation. Asymmetric routes and clock error limit their precision. We use only local intervals to evaluate the 1 ms target.

Relay databases occupied 27.01 to 27.56 MiB in the four converged runs. The database directories were unchanged. The additional 34 bytes per signed header still consume storage. Retaining a proof index would be a separate operator decision. These trials did not measure proof serving.

The [event counts](readiness/wan-long/events.json) and [build dependencies](readiness/wan-long/packages.json.gz) accompany the site records. The five full runs had no cgroup swap use or CPU throttling. Other processes on the UK and Japan hosts read pages from swap. Vast.ai reported $3.911 for this experiment including the build, rehearsal, failed provisioning attempt and extra control. Compute cost $3.610, disk $0.268 and transfers $0.033. All rentals were removed.

### Verify the published measurements

Install the [Python dependencies](#reproduce-the-replay) and run these commands from the repository root. The checker verifies the conflicting tips separately. A successful archive check means the observations agree with the report. It does not certify that all runs converged or met the performance limits.

```sh
cold=results/readiness/wan-long-sync
live=results/readiness/wan-long
(cd "$cold" && shasum -a 256 -c SHA256SUMS)
(cd "$live" && shasum -a 256 -c SHA256SUMS)
python3 readiness/wan_long_report.py "$cold" --live "$live"
```

### Three-host trial design

Keep the [proposed limits](#thirty-mainnet-epochs-and-local-relays) unchanged. Additional synchronization time must be below 1%. Additional p99 latency must be below 1 ms for both forging and validation. Additional memory must be below 2%. The design must require no new persistent database. A private trial cannot establish readiness on its own. The separate requirement for at least 30 consecutive mainnet epochs still applies.

Use three separate Linux hosts with swap disabled. Use one compact node binary for both private network identifiers. Match CLI and node hashes across hosts. Assign two distinct physical cores to each node. Reserve separate cores for the proxy threads and driver. Check CPU affinity and record swap and throttling counters. Host activity outside our allocation remains uncontrolled. Route traffic over private SSH tunnels with a 100 Mbit/s limit per proxied connection and direction. Record clock probes and round trips. Use local clocks for all acceptance measurements.

In setup the Japanese host read pages from swap outside the allocation. Report host-wide swap page deltas for each live run and for the entire cold series on each machine. Flag affected intervals and keep them in the results. Reject any swap use in a benchmark cgroup, any nonzero cgroup swap allowance and any increase in CPU throttling. The single-host analysis continues to require zero host activity as well.

#### Cold synchronization

At A prepare two signed chains with the [Linux trial workload](#reproduce-the-linux-synchronization-trial). Use 8,194 blocks spanning 25 private epochs. Require the same slots, 71,511 signed payments and body hashes in both modes. Keep the two source nodes up. Run one fresh peer at a time at B or C. Use all six permutations of disabled, repeated disabled and enabled on each link. Alternate which site goes first each round. Keep all 36 observations. Require the expected tip and active stake root at every peer.

For each link use the median of six within-round percentage changes from the designated disabled run. Measure from the first proxy read to local validation of block 8,194. Report the full range, differences between the identical baselines and sensitivity to using their mean. Also report progress at 1,026 and 4,098 blocks, traffic, process CPU time, garbage collection and peak resident memory. Treat a result close to the noise level as inconclusive.

#### Live forging and validation

Run three producer and relay pairs with an observer at B. Use the same 2,875 initial stake weights and 17,865 signed payments in 2,048 batches. Use 75 ms slots, a security parameter of 200 and 4,000 slots per epoch. Each run lasts 2,250 seconds and reaches the eighth private epoch. Use the order `0-off`, `0-on`, `1-on`, `1-off`. Keep any short rehearsal separate. Stop the observer after 38% of the interval. Require it to resume and to synchronize twice from empty stores. Compare all final tips and stake roots.

Report each pair by site and role. Include losing forks and the first local forge in each epoch in the primary forging p99. Measure from the mempool snapshot event to the forged block event. For validation pair the ledger push and valid candidate events by adopted block hash on each node. Count missing intervals separately. Report changes in p99 latency and peak resident memory. Describe propagation and chain switches separately. Live height and packing can vary with leadership. Use the fixed chains for the primary synchronization comparison.

Independently reconstruct the payment IDs, block body hashes, active stake roots and header commitments in Python. Check payment signatures and parent links. The nodes validate KES signatures and execute the ledger rules. The offline checker relies on exported pool weights. Synthetic payments exercise sampled mainnet transaction counts and sizes. They do not reproduce mainnet script execution, state size or topology.

### Reproduce the longer three-host trial

Use the [Linux prerequisites](#reproduce-the-linux-synchronization-trial) and [long-chain build](#reproduce-the-longer-chains) through the step that creates the fixture. The experiments use `validate-compact` and the same executable for both modes. See [devnet/build.sh](../devnet/build.sh) for the source pins. Use matching copies of the executable, native libraries and CLI on three x86-64 hosts. Set `node` and `cli` to the executable paths. Use a private working directory `lab` on each host. Select eight CPU IDs on distinct physical cores in the Bash array `cpus`. We used `(1 2 3 4 9 10 11 13)` at A and `(0 1 2 3 4 5 6 7)` at B and C.

Use the [private relay and clock tunnels](#reproduce-the-three-host-pilot) for all three hosts. Forward A's loopback ports `24300` and `24301` to the same local ports on both B and C. Keep signing keys private. Allow each tunnel to reach only its peer's loopback services.

#### Fixed chains

On A use the fixture with the 8,192-row trace and the common weights. Run the following commands in order.

```sh
python3 readiness/wan_long.py prepare "$build/scheduled" "$node" "$cli" \
  "$lab/fixture" "$lab/srv" "$lab/cold"
python3 readiness/wan_long.py serve "$build/scheduled" "$node" "$cli" \
  "$lab/srv" "$lab/cold" --cpus "${cpus[@]}"
```

Once `$lab/srv/shared/ready.json` appears, copy only `$lab/srv/shared` to `$lab/shared` on B and C. List the receiver order from the repository root.

```sh
PYTHONPATH=readiness python3 -c 'from scheduled import sync_order
for i, item in enumerate(sync_order()):
    print(i, item)'
```

For indices 0 through 35 run the following command once per index. Use B for `near` and C for `far`. Wait for each command to finish before starting the next.

```sh
python3 readiness/wan_long.py receive "$node" "$cli" \
  "$lab/shared" "$lab/cold" "$index" --cpus "${cpus[@]}"
```

Keep an ordered [attempt log](readiness/wan-long-sync/attempts.json) with the UTC launch time for every invocation. Match the index, trial, role and mode to the printed order. For successful peers copy `elapsedUs` from the result and set `outcome` to `complete`. For a tip timeout record `timeoutSeconds` of 240 and `outcome` of `timeout`. Record any retry separately at the same index. Save the log as `attempts.json` alongside the other exports.

On A run `touch "$lab/srv/done"` and wait for the sources to stop. Merge the three `cold` directories into a fresh directory `cold` on the analysis machine. Place a copy of [weights.json](readiness/weights.json) in its parent. Build the ordered run list and verify the results.

```sh
PYTHONPATH=readiness python3 - "$cold" <<'PY'
import sys
from pathlib import Path
from scheduled import read, write, sync_order
p = Path(sys.argv[1])
write(p / "runs.json", [read(p / f"{i}-{r}-{m}.json") for i, r, m in sync_order()])
PY
python3 readiness/wan_long_report.py "$cold" --write
```

#### Live network

On the analysis machine make a separate `demand` directory with the same `weights.json` and the 2,048-row [live trace](readiness/wan-long/traffic.csv). Use `python3 readiness/wan.py prepare "$cli" "$demand" "$fixture" --extended`. Distribute the fixture as in the [original pilot](#reproduce-the-three-host-pilot). Use a new working directory per run and the same Unix start time on all hosts within a run. Launch each site at least 30 seconds before that time. Use lower case site names and the order above.

```sh
python3 readiness/wan.py trial "$node" "$cli" "$fixture" "$runs/$label" \
  "$site" "$mode" "$start" --extended --cpus "${cpus[@]}"
```

For the separate 100-second rehearsal use `smoke-on`, mode `on` and append `--quick`. Save each `worker.json` in `$exports/$label/$site/`. Put a copy of the live `traffic.csv` in a fresh output directory `$live` beside `$cold`. For a converged series, generate the reports and then recompute them without writing.

To preserve a final-block split like the one observed in `1-off`, run `python3 readiness/wan_long.py export-tip "$runs/1-off" end.json` on each site before discarding its database. Put each `end.json` beside the corresponding `worker.json`. Keep all the original exports. Use a separate label `retry-off` for the additional control. The checker requires the two different empty tips to extend the same parent and verifies both branches. It only includes the first planned pair in `pairs`.

```sh
python3 readiness/wan_long_report.py "$cold" --live "$live" --pack "$exports" "$fixture" --write
python3 readiness/wan_long_report.py "$cold" --live "$live"
```

[Back to the experiment index](#experiment-index)

## Validation during competing forks

The UK relay took 46.163 ms at p99 in the first [distributed control](#longer-trials-across-three-hosts). The corresponding enabled run took 67.466 ms. The interval starts when ChainDB pushes a block and ends when it reports a valid candidate. It includes ledger work and changes to the selected chain. A slow observation alone cannot tell us how much of that time went into checking commitments.

**The delay persisted on blocks with no apparent branch switch.** When we restrict both runs to apparent chain extensions away from the reward deadline, the UK relay still took 19.290 ms longer at p99 with commitments enabled. The original limit applies to the change in p99 over the full sample. These subsets help locate the delays and do not change the result.

### Rechecking the distributed runs

| UK relay in the planned pair | Control p99 | Enabled p99 | Difference |
| --- | ---: | ---: | ---: |
| All measured intervals | 46.163 ms | 67.466 ms | +21.303 ms |
| Excluding the first block after each reward deadline | 34.318 ms | 56.788 ms | +22.470 ms |
| Also excluding inferred branch switches | 29.339 ms | 48.629 ms | +19.290 ms |

We reproduced all 24 sets of validation statistics from the four converged [three-host runs](#live-results). They include the supplementary control. The divergent control remains separate. We could match 48,251 intervals and lacked a matching endpoint for 4,183 others.

The previous valid tip suggested a switch in 7,382 of the measured intervals (15.3%). We saw a similar proportion among the slowest intervals on each node (83 of 495 or 16.8%). All 170 measured first blocks past the reward deadline were in that tail. Another 22 had no matching endpoint. Of the 495 slow intervals, 34 met both conditions and 276 met neither.

The deadline is a useful place to look for expensive ledger work in this accelerated testnet. We identified that pattern while inspecting these same records. We cannot tell from these logs how much reward work was left or whether garbage collection coincided with it.

### Six nodes on one host

All three relays agreed on the final tip and stake root in each run. The independent checker reproduced all 1,753 commitments in the two enabled chains. Each network included the same 8,919 signed payments. Their placement in blocks varied.

| Execution order | Blocks | Range of validation p99 across nodes | Highest p99 inside commitment markers | Host swap pages read |
| --- | ---: | ---: | ---: | ---: |
| Control 0 | 896 | 25.363 to 31.511 ms | Disabled | 6,173 |
| Enabled 0 | 874 | 28.745 to 39.221 ms | 0.802 ms | 5,279 |
| Enabled 1 | 879 | 26.954 to 35.522 ms | 0.266 ms | 2,563 |
| Control 1 | 842 | 29.834 to 55.517 ms | Disabled | 2,045 |

Five of six nodes exceeded the proposed 1 ms increase in the first pair. In the second pair five of six were faster with commitments and one was 0.902 ms slower. The two controls differed substantially. The host read 16 KiB pages from swap in every run and wrote none. Those counters cover the entire machine. The table reports time inside the final block's commitment markers separately because it cannot establish the total cost of enabling commitments.

#### Which blocks were slow?

We matched 20,633 intervals on the adopted chains. In all of them the previous-tip inference agreed with the explicit selection history. A switch occurred in 1,880 measured intervals (9.1%) and 19 of the 216 slow intervals (8.8%). Of 94 measured blocks just past the reward deadline, 92 were in that tail. These observations support the pattern seen in the distributed trial.

We compared identical blocks on nodes that switched branches and nodes that extended their chain. The median extra time for the final block ranged from 0.090 to 0.112 ms for producers and 0.130 to 0.176 ms for relays across the four local runs. Some individual differences exceeded 20 ms. In the distributed runs the medians ranged from −0.102 to +0.024 ms across both roles. This comparison cannot capture the time required to push earlier blocks on a competing branch.

The distinction matters for 425 local measurements that ended a candidate containing multiple blocks. In enabled run 1 the largest per-node p99 for those candidates was 63.532 ms measured from the first push. The largest p99 measured from the last push was 10.167 ms. These small groups have fewer than 100 observations per node so p99 is their maximum. The [summary](readiness/fork-latency/summary.json) preserves both measurements. Another 313 adopted block observations lack an interval. We found a push without a matching tip event for 307 of them. Six had no push on a producer before shutdown.

#### Collection pauses and measurement limits

Of the 108 slow intervals with commitments enabled, two spent at least 1 ms inside the commitment markers. In one case the markers covered 1.025 ms of a 31.626 ms interval. In the other they covered 24.485 ms of 26.954 ms. Garbage collection overlapped 0.727 and 24.052 ms respectively.

In the full interval from the final push to a valid candidate, 101 of 108 slow enabled observations overlapped at least 1 ms of collection. In 37 it covered more than half the elapsed time. The corresponding counts for control 0 were 47 and 20 of 54. The association was present with the feature disabled too.

**Control 1 failed the clock alignment check.** Starting at slot 10,642 all six processes showed a discrepancy of about 116 ms between the node timestamps and the runtime event clock. We retained the raw timing series and made no adjustment. We withheld every comparison between those clocks for that run. Its node timings remain in the table and the clock change limits their interpretation.

Using only the runtime clock we can also examine the narrower span from the beginning of ledger application through the last validation marker. In that span 38 of 108 slow enabled intervals and 33 of 108 slow control intervals overlapped at least 1 ms of collection. The enabled span includes commitment work. This comparison cannot establish what caused the pauses on the distributed network.

#### Replaying identical arrivals

The [Linux replay](#replaying-fixed-arrivals-on-linux) held the arrival order fixed across 36 processes. The UK relay’s 21.303 ms gap did not recur. Identical controls sometimes differed by more than 1 ms. Stake preparation showed a repeatable allocation cost on empty blocks. Its effect on live validation remains uncertain. The [readiness criteria](#thirty-mainnet-epochs-and-local-relays) remain unchanged.

### Fork analysis design

We published the [local trial plan](https://github.com/jtranq/cardano-consensus-commitments/blob/97244a6/VALIDATION.md) before the four timed runs.

The original exports kept the first push and candidate timestamp by hash. They retained switch counts but did not identify each switch. On inspection the largest intervals recur just beyond slot 1,618 within each private epoch. The [ledger rule](https://github.com/jtranq/cardano-ledger/blob/4d36cc26f1bd9542db73623119b2f80476ee0d35/eras/shelley/impl/src/Cardano/Ledger/Shelley/Rules/Rupd.hs#L101-L151) requires an unfinished reward calculation to complete after twice the [randomness stabilisation window](https://github.com/jtranq/cardano-ledger/blob/4d36cc26f1bd9542db73623119b2f80476ee0d35/eras/shelley/impl/src/Cardano/Ledger/Shelley/StabilityWindow.hs#L28-L35). For the private parameters that is twice the ceiling of 800 divided by 0.99. The first adopted block strictly after this point is a timing marker. The reward calculation could have finished earlier.

We classified an observation on the final chain as a likely switch if the previous valid tip was outside that chain. This inference depends on the recorded sequence of valid tips. The original exports do not let us check it directly.

For the local diagnostic we ran three pairs of producers and relays on a 16 GiB Apple M5 with macOS 26.4. We used one traced compact executable in both modes. Each process ran with `-N2 -M768m -T -s -l-agu`. We started a fresh private network for each run and reused the [1,024-batch trace](readiness/traffic.csv) and [2,875 pool weights](readiness/weights.json).

Each run had 15,000 slots of 25 ms and reached four private epochs. We retained 4,000 slots per epoch, a security parameter of 200 and an active slot coefficient of 0.99. We configured relay links for 100 Mbit/s with round trips of 30, 62 and 82 ms to approximate the distributed delays in slots. We excluded the startup rehearsals. The faster clock, tracing, common host and simulated links limit comparisons with the distributed runs.

### Reading the measurements

Each producer and relay has its own p99 for each run. We take the observation at rank `ceil(0.99 × count)` after sorting from fastest to slowest. We call all intervals at or above that value the tail. We count how often an event occurs there and how often it occurs across all observations. Multiple nodes observe the same block. These counts are descriptive and the observations are correlated.

One [candidate](https://github.com/jtranq/ouroboros-consensus/blob/13d4c632864fe207f94de1d3dc4bac398cf03837/ouroboros-consensus/src/ouroboros-consensus/Ouroboros/Consensus/Storage/ChainDB/Impl/ChainSel.hs#L1304-L1352) can contain several blocks. Only the tip gets a `ValidCandidate` timestamp. We retain the published definition of validation time from the first push of that hash to the first matching `ValidCandidate`. This includes [chain selection](https://github.com/jtranq/ouroboros-consensus/blob/13d4c632864fe207f94de1d3dc4bac398cf03837/ouroboros-consensus/src/ouroboros-consensus/Ouroboros/Consensus/Storage/ChainDB/Impl/ChainSel.hs#L903-L979). We leave missing endpoints out. In the new runs we also measure from the first push of the entire candidate to that same end event. Both intervals exclude work before the first push they measure.

In the local runs we replay each node's selection history from the parent links of forged blocks. We check that a rollback to a common ancestor agrees with an explicit `SwitchedToAFork` event. For the same-block comparison we require a measurement on all three producers or all three relays. For each hash with both paths we subtract the median for nodes that extended their chain from the median for nodes that switched. Hardware, arrival order and prior work can still differ.

We align GHC events to the node clock using the runtime's wall clock record. We match each set of validation markers to a push by slot and order. If a span falls outside its push interval by more than one microsecond we withhold every overlap that needs both clocks for that process. We sum disjoint spans for the transaction trie, stake cache hit or rebuild, combined root and preparation of the next stake root. These times include any pauses within those markers. We merge overlapping collection windows across runtime threads before measuring overlap. Memory allocated while building a commitment can trigger collection later. The markers cannot measure this indirect cost.

### Reproduce the six-node trial

Use the [Python dependencies](#reproduce-the-replay) and run the following from the repository root. The [export](readiness/fork-latency) includes the signed payments, adopted headers, stake inputs, selection events and runtime intervals. The report also reads the [prior distributed measurements](readiness/wan-long). The Python checker verifies payment signatures, body hashes and commitments. It uses the exported stake snapshots. The nodes perform KES and ledger validation.

```sh
out=results/readiness/fork-latency
(cd "$out" && shasum -a 256 -c SHA256SUMS)
python3 readiness/fork_report.py "$out"
```

To collect new evidence use the [build prerequisites](#reproduce-the-three-host-pilot) and a fresh directory. Use Bash with GHC 9.6.7 and `cardano-cli` 11.7.0.0. Set `VRF_ARCHIVE` if the [pinned compact build](#reproduce-the-longer-chains) needs a separate libsodium archive.

```sh
set -eu
umask 077
build="$PWD/.work/fork-build"
bash devnet/build.sh "$build" validate-compact
(
  cd "$build"
  printf '\npackage ouroboros-consensus\n  flags: +commitment-trace\n' >> cabal.project
  opts=(--enable-optimization=1 --disable-benchmarks --disable-documentation
        --disable-library-profiling --disable-executable-profiling)
  if [[ -n ${VRF_ARCHIVE:-} ]]
  then
    opts+=("--ghc-option=-optl$VRF_ARCHIVE")
  fi
  cabal build exe:cardano-node "${opts[@]}"
  cp "$(cabal list-bin exe:cardano-node "${opts[@]}")" traced
)
lab=$(mktemp -d /tmp/cc-fork-XXXXXXXX)
cli=$(command -v cardano-cli)
python3 readiness/wan.py prepare "$cli" results/readiness "$lab/fixture"
trial=("$build/traced" "$cli" "$lab/fixture" "$lab/work")
python3 readiness/fork_trial.py "${trial[@]}" --quick
python3 readiness/fork_trial.py "${trial[@]}"
cp results/readiness/weights.json "$lab/"
ln -s "$PWD/results/readiness/wan-long" "$lab/wan-long"
python3 readiness/fork_report.py "$lab/output" --pack "$lab/work" "$lab/fixture" --write
python3 readiness/fork_report.py "$lab/output"
```

Keep the fixture and working directory private. A fresh fixture changes the signing keys and block hashes. The short rehearsal is excluded from the export.

[Back to the experiment index](#experiment-index)

## Replaying fixed arrivals on Linux

The [live fork trial](#validation-during-competing-forks) saw a 21.303 ms validation p99 increase on one relay. In that experiment the enabled and control nodes saw different arrivals. In the local follow-up one machine's wall clock also moved relative to the runtime clock. Can we reproduce a validation penalty with the arrival order fixed and measure where the time goes?

### Fixed arrival results

**Replaying identical arrivals did not reproduce the UK relay’s 21.303 ms increase. The 1 ms limit remains unproven.** Without the extra commitment and ledger timing markers, two of six pairs exceeded 1 ms from the first ledger push. One of six exceeded it from the last push, the interval used in the live trial. Identical controls also differed by more than 1 ms. This test leaves the cause of the distributed delay open.

All 36 processes selected the expected tip after every arrival, including 4,680 switches across 41,616 arrivals. The independent Python implementation reproduced the commitments on 1,026 main blocks and all 130 competing blocks using the recovered pool weights. Repetitions reuse the same signed inputs. The four short private epochs use simple payments and omit mainnet script execution and network traffic.

The table reports medians of six p99 differences in milliseconds. Parentheses give the smallest and largest differences. A positive value means the enabled run or the second control took longer than the first control in the same round. The [original plan](https://github.com/jtranq/cardano-consensus-commitments/commit/59f1c50bf59d93feadd8318c4cc1aeddd7b3e38a) and the [second build](https://github.com/jtranq/cardano-consensus-commitments/commit/eb9b7b2dfdfcb11732c1133660ece5638e5b5fb2) were specified before Linux timing.

| Interval | Enabled minus control | Identical controls |
| --- | ---: | ---: |
| First push, all markers | +0.336 (−1.985 to +1.299) | +1.703 (−1.000 to +2.471) |
| Last push, all markers | +0.704 (−1.985 to +2.260) | +1.514 (−0.209 to +2.487) |
| First push, fewer markers | −0.428 (−1.908 to +1.723) | −0.966 (−1.584 to −0.348) |
| Last push, fewer markers | −0.0001 (−1.908 to +2.362) | −0.288 (−1.584 to +1.647) |
| Ordinary extensions, fewer markers | −0.590 (−2.804 to +0.409) | −1.513 (−3.167 to +0.828) |
| Branch switches, fewer markers | −4.215 (−6.521 to +0.163) | −3.095 (−5.636 to +3.747) |

Each process made 1,026 candidate decisions. The p99 for the 130 switches alone is the second slowest observation. The repeated controls show why a negative difference here gives little evidence of a speedup. With fewer markers the p99 for the selection change itself rose at most 0.013 ms. The median elapsed time difference for the entire process including startup and shutdown was +29 ms. Each process ran for about 1.8 seconds and read local files. This does not measure synchronization overhead.

#### What happened during slow validations

The 11 slowest candidates per process give 396 observations across both builds. All 108 forced reward completions fell in this group. Garbage collection overlapped at least 1 ms of 269 observations and more than half the duration of 53. These counts overlap. They do not identify which allocations triggered a collection. Of the 396 observations, 111 involved a branch switch.

Across the six enabled processes with all markers the p99 of the measured commitment work ranged from 0.084 to 0.137 ms. None of their 66 slow candidates spent 1 ms inside the commitment markers. This measurement excludes indirect effects such as collection pauses later in the block.

#### Allocation and peak memory

The [paired results](readiness/fork-replay/summary.json) distinguish the cumulative bytes allocated during a run from peak resident memory. The memory target applies to peak usage. With fewer markers the median enabled process allocated 4.12 GB over its lifetime and peaked at 245 MB resident.

| Median paired change | All markers | Fewer markers | Identical controls with fewer markers |
| --- | ---: | ---: | ---: |
| Allocation on the validation thread between first push and valid candidate | +4.15% | +3.27% | −0.0004% |
| Whole process heap allocation | +2.28% | +1.81% | −0.013% |
| Peak resident memory | −1.55% | −1.34% | −0.92% |

No enabled pair exceeded the 2% peak memory limit. The largest increase was 0.40%. Identical controls differed by up to +7.40%, so a live node memory claim would be premature. With fewer markers the validation thread allocated 72.19 MB more at the median. The change ranged from +3.2706% to +3.2730%. This was the most repeatable cost.

After timing we compared the 130 empty siblings to look for the source of that allocation. All six marked runs agreed on the 638 slots where the node prepared part of the next stake root. We used those slots to group the runs with fewer markers. For each slot we took the median of six paired differences and then the median across slots in the group.

The 72 siblings with preparation allocated an extra 64,736 bytes each at the median. The other 58 allocated an extra 5,124 bytes. Both groups had zero median difference between identical controls. The first block separately allocated an extra 10.81 MB while building the initial root. The [preparation loop](https://github.com/jtranq/ouroboros-consensus/blob/ffb274155a356fc5444ecaaccbe5dd15733a2637/ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Ledger/Commitment.hs#L93-L112) processes up to 16 pools per block. Reducing its temporary allocations is worth testing on the same schedules. The groups cover different slots and cannot establish that preparation caused the live delay.

#### Host and cost

Both builds ran on one rented AMD Ryzen 9 7900 host running x86-64 Linux 6.8.0-149 with GHC 9.6.7. CPUs 6 and 7 were on different physical cores. The cgroup disabled swap. We saw no change in host swap counters or cgroup throttling counters during any run. Other workloads could still share the host. The first build attempt required rebuilding the static native libraries with `-fPIC`. Both rehearsals were excluded. All planned measurements completed. The provider charged $0.134 in total including $0.125 for compute, $0.008 for disk and $0.001 for transfer. The host was destroyed after export.

### Replay design

Use the [compact implementation](#longer-chains-on-simulated-links) with the [fixed workload](#fixed-block-schedule-and-compact-cache). Generate a private enabled chain and a disabled chain once. Use the same 8,919 signed payments, 2,875 initial pool weights, 1,026 main blocks at 42-slot intervals and four private epochs in both. Each epoch lasts 14,000 slots. The active slot coefficient is one and the security parameter is 700. Check that both modes have identical transaction bodies, slots and parent relationships. The two networks have different genesis hashes and signed headers. Within a mode require byte-identical blocks across repetitions.

At each positive height divisible by eight and at the first height of each new epoch, first deliver an empty sibling signed for the preceding slot. Deliver the next main block before its parent. The sibling should remain selected. Then deliver the parent. The longer branch should cause a one-block rollback and two ledger pushes. Check the tip after every arrival and require explicit switch events. These 130 switches include a change of branch from the previous epoch at slot 42,000. This schedule tests short forks. It does not reproduce a particular live fork.

Use six rounds. Each round uses a control, a second identical control and an enabled replay. Cover each permutation once in lexicographic order of the labels `off`, `on`, `repeat`. Start each replay in a fresh process and database on the same two Linux CPUs with swap disabled. Use two GHC capabilities and a 512 MiB heap limit. Record CPU and memory conditions. Separate build checks and rehearsals from measured runs. Keep failed measurements visible.

Measure each candidate from its first ledger push to `ValidCandidate`. Separately report the interval from its last push to that endpoint for comparison with the live trial. Include all candidates, even those later orphaned. Compute p99 per process by nearest rank. Compare enabled p99 against control p99 and report the median and range of the six paired differences. Also compare the two identical controls. Report ordinary extensions and switches separately.

Use GHC event time for ledger application, forced reward completion, commitment computation, selection and collection pauses. Count only the union of overlapping collection intervals. Record the chain selection thread's allocation counter and whole-process heap allocation and peak resident memory. Check the same thread before subtracting counters. The trace itself has a cost. Correlation with a collection cannot identify which allocation caused it.

This experiment isolates validation in ChainDB. It excludes network transport, live forging and synchronization. It cannot certify the [mainnet acceptance criteria](#thirty-mainnet-epochs-and-local-relays).

### Checking the cost of the markers

The local rehearsal reproduced the selected tip after each arrival. It also recorded the three forced reward completions. Before the Linux comparisons we added a sensitivity check. Repeat all six rounds with the same source, binary options and inputs except for disabling the ledger application and commitment phase markers in the consensus package. Keep the ChainDB, allocation, collection and reward measurements. Run the original design first and report the two builds separately. Commitment markers run more often with the feature enabled and can change allocation and collection timing themselves.

The [ledger marker](https://github.com/jtranq/cardano-ledger/commit/1b9b2ad0b4ff6af299258bd370cfe0d0a25ba11d) is off by default. The [block exporter and replay driver](https://github.com/jtranq/ouroboros-consensus/commit/ffb274155a356fc5444ecaaccbe5dd15733a2637) are confined to the database synthesizer. The inputs contain signed blocks and public genesis configuration. Replaying them requires no signing keys.

### Reproduce the fork replay

Use the [Python dependencies](#reproduce-the-replay) to check the [exported schedules and event records](readiness/fork-replay) from the repository root. The checker verifies the payment signatures and reconstructs every body hash. It checks parent links, the main and competing commitments against recovered stake snapshots, all adoption events and the timing arithmetic. Node replay performs KES and ledger validation. The Python checks do not independently execute the reward or stake rules.

```sh
out=results/readiness/fork-replay
(cd "$out" && shasum -a 256 -c SHA256SUMS)
python3 readiness/fork_compare.py "$out"
```

To run the experiment again use a fresh Linux build directory and the [native build prerequisites](#build-and-acquire-the-fixture). Use GHC 9.6.7 and Cabal 3.12.1.0. Install the Protocol Buffers compiler and development packages for Snappy and liburing. For static libraries build the Cardano fork of libsodium and libsecp256k1 with `-fPIC`. Put their `pkg-config` files and BLST's on `PKG_CONFIG_PATH`. On Linux the examples below assume the pinned libsodium provides the VRF functions directly.

Use Bash and select two allowed CPU numbers on separate physical cores. The machine or its cgroup must have swap disabled. Each fresh replay uses the same exported schedule. The runner excludes the rehearsal. The second build keeps the reward and ChainDB markers. Verify the results with the same checker.

```sh
set -eu
umask 077
build="$PWD/.work/replay-build"
lab=$(mktemp -d)
cp results/readiness/{traffic.csv,weights.json} "$lab/"
out="$lab/evidence"
mkdir "$out"
cp results/readiness/fork-replay/*.cbor.gz "$out/"
python3 readiness/fork_schedule.py "$out" --unpack "$lab/data"
bash devnet/build.sh "$build" fork-replay
cp "$build/scheduled" "$build/marked"
cpus=6,7
run_series() {
  taskset -c "$cpus" python3 readiness/fork_runner.py "$build/$1" "$lab/data" "$lab/test-$1" --smoke
  taskset -c "$cpus" python3 readiness/fork_runner.py "$build/$1" "$lab/data" "$out/$1"
}
run_series marked
(
  cd "$build"
  sed -i 's/flags: +commitment-trace/flags: -commitment-trace/' cabal.project
  opts=(--enable-optimization=1 --disable-benchmarks --disable-documentation
        --disable-library-profiling --disable-executable-profiling)
  cabal build exe:db-synthesizer "${opts[@]}"
  cp "$(cabal list-bin exe:db-synthesizer "${opts[@]}")" reduced
)
run_series reduced
python3 readiness/fork_compare.py "$out" --write
python3 readiness/fork_compare.py "$out"
```

To generate new private blocks use a short path for sockets. Supply the [compact node without extra markers](#reproduce-the-longer-chains) as `$node` and use `cardano-cli` 11.7.0.0. Keep the private workspace separate from the export. The generator recovers active pool weights by restarting the node on the signed main chain at each epoch. Disposable keys change the hashes between generations.

```sh
private=$(mktemp -d /tmp/cc-replay-XXXXXXXX)
cp results/readiness/{traffic.csv,weights.json} "$private/"
python3 readiness/fork_schedule.py "$private/export" \
  --generate "$build/marked" "$node" "$(command -v cardano-cli)" "$private/work" \
  --unpack "$private/data"
```

[Back to the experiment index](#experiment-index)

## Allocation comparison design

The previous replay associated roughly 60 KB of extra allocation with preparing the next stake root on empty siblings. Test a fixed-width encoder against the compact implementation. Both must accept the same signed blocks and reproduce all 30 mainnet stake roots. The shared integer encoder also affects the combined root. No header bytes, rules or batch sizes change.

First alternate the build order for ten pairs of processes computing roots from the archived distributions. Compare the median time and allocation per epoch within each process. Then use the balanced five-position order from the fixed schedule for ten rounds with five processes each. Include each build with the rule disabled and enabled plus an identical repeat of the original disabled binary. Use the same [signed arrivals](readiness/fork-replay) and reduced tracing for all processes. Require every branch decision and reward completion to match.

The primary comparison is the change in validation thread bytes between enabled and disabled runs of each build. Compare cumulative process allocation separately. Record peak resident memory and the change in p99 validation from both the first and the last ledger push. Report all ten paired differences, including identical controls. Host swap counters cover each replay. This is an exploratory local comparison. It cannot certify live latency, memory or synchronization.

### Allocation results

**The new encoder removed about 45% of the additional allocation on the validation thread.** The [compact implementation](https://github.com/jtranq/cardano-ledger/commit/ae4749768069cc88c9f10798fd8e04d6c91cdc58) built lists of bytes for every integer and copied both child digests before combining them. The [measured revision](https://github.com/jtranq/cardano-ledger/commit/83081d14e3631a340ffd3ec38cf5abdfe635134e) fills a single 45-byte leaf or 65-byte branch directly. It uses the same BLAKE2b-256 library, field order and tags. Subsequent cleanup renamed one local variable.

Before the [paired experiment](https://github.com/jtranq/cardano-consensus-commitments/commit/6ca02fd799115c5122dcf0d46b845bb57dd951b0) we tried several encodings locally. Eliminating integer lists alone cut allocation by about 45% for a cold stake root. The selected version also writes the leaf and branch directly. The table below covers only the two versions in the paired experiment.

All 600 roots from the [archived pool weights](readiness/encoding/pools.bin.gz) matched the Python reference for epochs 640 through 669. Median allocation per root fell from 9.88 MB to 3.60 MB. Median time fell from 3.62 to 2.88 ms. The median of the ten within-pair percentage changes was −18.82% for time and −63.62% for allocation. These measurements exclude ledger processing and input decoding.

All 50 processes accepted the same scheduled blocks for their mode and made all 6,500 expected branch switches. The [measurements](readiness/encoding/summary.json) use each executable's own disabled run as its control. The last column compares two runs of the original disabled executable. Each cell gives the median of ten paired changes.

| Metric | Original | New encoder | Identical controls |
| --- | ---: | ---: | ---: |
| Additional validation thread allocation | 72.22 MB | 39.90 MB | 0.009 MB |
| Relative validation thread allocation | +3.27% | +1.81% | +0.0004% |
| Whole process allocation | +1.80% | +1.00% | −0.006% |
| First block validation allocation | +10.81 MB | +4.38 MB | 0 MB |
| Peak resident memory | −0.16% | +1.28% | +0.42% |
| Validation p99 from first push | −3.410 ms | +0.741 ms | +0.099 ms |
| Validation p99 from last push | −3.410 ms | +0.682 ms | +0.640 ms |

Every pair saved at least 32.24 MB on the validation thread when comparing the enabled builds directly. This is a 1.42% reduction in total allocation on that thread. The 45% figure refers only to the extra bytes above the disabled baselines. Allocation counts include temporary objects.

**These measurements do not establish lower latency or peak memory.** The 16 GB Apple M5 recorded host swap activity during all 50 replays. With the new encoder, peak resident memory exceeded the 2% limit in three pairs and reached +8.02%. Validation p99 increased by at least 1 ms in four pairs from the first push and three from the last. Identical controls crossed those bounds in two, four and five pairs respectively. The first process of each build took much longer overall (11.02 and 9.38 seconds). All runs are included. The earlier 30-epoch full replay used different code. The new encoder has only run on the archived distributions and private signed blocks so far.

### Reproduce the encoder comparison

Use the [Python dependencies](#reproduce-the-replay) to recheck the [records](readiness/encoding) without compiling a node. The checker verifies the ordered mainnet pool rows, independently recomputes the stake roots and checks the fork traces against the signed schedules.

```sh
base=results/readiness
(cd "$base/encoding" && shasum -a 256 -c SHA256SUMS)
python3 readiness/encoding.py "$base" "$base/encoding"
```

For fresh measurements use the [fork build prerequisites](#reproduce-the-fork-replay) and GHC 9.6.7. The isolated executable pins `cardano-crypto-class` 2.6.0.0. The node project resolves 2.6.0.1 for both builds. Both replay drivers disable the extra ledger and commitment markers and retain the ChainDB and reward events. The archived fixtures avoid a full mainnet download.

```sh
set -eu
base=results/readiness
lab=$(mktemp -d)
gzip -dc "$base/encoding/pools.bin.gz" > "$lab/pools.bin"
for version in base new
do
  bash scripts/build.sh "$lab/root-$version" "encoding-$version"
  bash devnet/build.sh "$lab/node-$version" "encoding-$version"
done
python3 readiness/encoding.py "$base" "$lab/runs" --run "$lab/pools.bin" \
  "$lab/root-base/commitment-pair" "$lab/root-new/commitment-pair" \
  "$lab/node-base/scheduled" "$lab/node-new/scheduled"
python3 readiness/encoding.py "$base" "$lab/runs"
```

[Back to the experiment index](#experiment-index)

## Reusing the signed header

A node can receive the same header twice. [ChainSync sends a serialized header and BlockFetch sends the serialized block](https://github.com/jtranq/ouroboros-consensus/blob/ffb274155a356fc5444ecaaccbe5dd15733a2637/ouroboros-consensus-diffusion/src/ouroboros-consensus-diffusion/Ouroboros/Consensus/Network/NodeToNode.hs#L200-L215). In the [36 recorded comparisons](readiness/sync-diagnostics.json) the median increase was 558,464 bytes over 8,194 blocks. Two copies of the 34-byte field predict 557,192 bytes. The proxy counted traffic in both directions and did not separate the protocols.

The [offline experiment](../readiness/sync_diagnostics.py) replaces the second header with a 32-byte hash in a 34-byte CBOR field. The receiver requires the exact requested header hash and checks the cached bytes against it. A cache miss requires the full block. A mismatched hash, body or length fails the check. All 2,312 signed blocks in the two fork fixtures reconstructed byte for byte, including competing branches. This exercise starts with known headers. A real node must still validate the recovered block and follow normal fork selection.

For each completed peer we subtracted the sizes of the signed headers from its recorded traffic and added one 34-byte reference per block. We applied the same model to the control and enabled paths. With one fetch and a cache hit per block, the median commitment overhead falls from 0.700% to **0.383%**. The projection holds all other bytes fixed. It excludes negotiation, retries, cache memory, framing changes and processing costs. The header field on disk stays unchanged. A live implementation would require peer negotiation, a bounded cache of exact header bytes and a full-block fallback. The change would benefit nodes without commitments too.

At the proxy cap of 100 Mbit/s the median extra traffic represents about 45 ms of serialization if sent at that rate. This calculation cannot predict synchronization time. Japan's median paired increase was 3.57 seconds. A trial should measure time waiting for a block batch, receipt to validation, outstanding requests, retransmissions and runtime pauses before proposing a protocol change.

## Synchronization variability

We rechecked the 108 completed peers in the three longer synchronization experiments. Each round has one enabled run and two runs of the same disabled binary. The original comparison uses the designated first control. This additional analysis asks whether changing just the control crosses the 1% limit. The Japan timeout remains a failed attempt alongside the 36 completed three-host peers.

| Six rounds per route | Median absolute gap between controls | Extra time vs first control | Extra time vs second control | Extra time vs mean control |
| --- | ---: | ---: | ---: | ---: |
| Mac, short link | 1.49% | +1.63% | −0.44% | +0.30% |
| Mac, long link | 0.99% | +0.62% | +0.58% | +1.40% |
| Linux, short link | 0.22% | +0.05% | −0.12% | −0.03% |
| Linux, long link | 1.00% | +0.76% | −0.49% | +0.01% |
| UK | 1.34% | −0.03% | +0.21% | +0.01% |
| Japan | 2.78% | +5.76% | +5.30% | +5.52% |

Identical controls differed by at least 1% in 19 of 36 rounds. Nine enabled runs exceeded or equaled 1% against both controls. Seventeen stayed below it against both. Ten changed sides depending on the control. Japan's median remained above 5% under all three comparisons. The noise alone cannot dismiss that result.

As a diagnostic we summed gaps between successive candidate timestamps above several thresholds, including startup to the first candidate. For Japan the median paired difference in time in gaps of at least 250 ms was +2.27 seconds. It was +1.76 seconds at 100 ms and +0.38 seconds at one second. These exploratory cutoffs are sensitive to observations crossing a threshold. They cannot distinguish a delayed network batch from a local pause. We kept every gap in the primary synchronization time.

For the next live test, fix the workload, rotate execution order, record identical controls and compare each route separately. Use a separate pilot to choose the number of rounds and the primary estimator before collecting confirmation data. Keep reporting both control comparisons and failures. Require the [original upper confidence bounds](#analysis-and-reporting) to clear every threshold. A noisy result leaves the target unresolved.

### Check the transport model

The command rechecks the payments, body hashes, commitments and peer endpoints in the existing archives. It requires the [Python dependencies](#reproduce-the-replay) and no live network.

```sh
python3 readiness/sync_diagnostics.py results/readiness
```

[Back to the experiment index](#experiment-index)

## Linux encoder and network timing pilot

We [fixed the design](https://github.com/jtranq/cardano-consensus-commitments/commit/3b01463576639b9a0b4820b47d358361b30d8bdd) before collecting new timings. This is a diagnostic pilot. The [acceptance criteria](#analysis-and-reporting) and the earlier results remain in force.

First repeat the [encoder comparison](#reproduce-the-encoder-comparison) on two distinct physical cores on Linux. Disable swap and check for CPU throttling. Keep all ten rounds. Compare allocation on the validation thread, process allocation, peak RSS and both p99 validation intervals within each round. Require all 600 roots and all 50 fork replays to match their fixtures. Only start the network trial after those checks pass.

Use the new encoder for the network trial. Generate the same 8,194-block payment schedule as the [previous three-host trial](readiness/wan-long-sync). Run one source and two receivers on separate machines. Rotate the order of the two disabled peers and the enabled peer over six rounds per route. Start each receiver with an empty database. Run one receiver at a time. Preserve timeouts separately and retry the same position. The primary estimate is the median paired percentage change in time to the final valid candidate against the designated first control on each route. Also report the repeat, the mean of both controls and the full range. Keep all stalls in the total.

Record the receiver's block requests, block arrivals at the forwarding proxy and ledger timestamps. Partition elapsed time at the point where the next required block is available. Report the remaining delay to candidate validation separately. This split describes the observed timeline. A delayed request can originate in the receiver and a late reply can include source processing. Neither observation alone identifies a network or consensus defect. The peer comparison covers synchronization. It cannot certify forging latency or replace the 30-epoch replay.

### Linux encoder results

All 600 stake roots matched the reference. Each of the 50 replays accepted all 1,156 signed arrivals and made the expected 130 chain switches. The [host record](readiness/encoding-linux/host.json) shows two separate physical cores on a Ryzen 9 9950X3D2. Swap was disabled and the CPU throttle counters did not change. We caught identical cached binaries before timing, rebuilt the changed library and checked all four executable digests. The comparison below uses only the distinct builds.

| Median paired change across ten rounds | Original enabled vs disabled | New enabled vs disabled | Identical disabled controls |
| --- | ---: | ---: | ---: |
| Validation thread allocation | +3.27% | +1.81% | 0.00% |
| Process allocation | +1.79% | +1.00% | 0.00% |
| Peak resident memory | −0.18% | −0.01% | +0.14% |
| Validation p99 from first ledger push | −0.424 ms | +0.153 ms | −0.127 ms |
| Validation p99 from last ledger push | −0.375 ms | +0.025 ms | −0.266 ms |
| Total fork replay time | +1.51% | +2.23% | +0.01% |

Allocation per cold stake root fell from 9.88 MB to 3.60 MB. Median paired root time fell 26.91%. The optimized build reduced extra allocation on the validation thread by about 45% on both platforms. That saving did not translate to a consistent latency improvement. Comparing the two enabled builds directly gave a median change of −0.03% in total replay time and +0.530 ms in first-push p99. The short local replay includes process startup and database work. It does not measure network synchronization.

The new implementation added at most 1.22% to peak RSS in the ten paired comparisons. An identical disabled control rose 5.42% in one round. The first optimized pair added 1.266 ms to p99 from both starts. The other nine stayed below 1 ms. We retained every pair in the [results](readiness/encoding-linux/summary.json). These observations do not establish a production bound.

To collect a fresh sample follow the [encoder procedure](#reproduce-the-encoder-comparison) with a swap-free Linux host. Use separate build directories for the two versions. Prefix the measurement command with `taskset -c 2,3` after selecting two distinct physical cores. To recheck the archive run the following commands.

```sh
base=results/readiness
(cd "$base/encoding-linux" && shasum -a 256 -c SHA256SUMS)
python3 readiness/encoding.py "$base" "$base/encoding-linux"
```

### Recovery after the Japan route stalled

The first 15 peers completed in the planned order. At position 15 the second disabled Japan peer in round three timed out three times. Another attempt exited before producing a measurement. A fresh tunnel between the same hosts did not restore throughput. An independent 1 MiB transfer through the original route delivered only 98,304 bytes in eight seconds at 23:20 UTC. The peer normally requires about 80 MB in 240 seconds.

We [amended the order](https://github.com/jtranq/cardano-consensus-commitments/commit/2bcdaf28af9e6753550e43b5a5f7ad390065b96c) before collecting further timings. We finished the UK peers in their original order with the Japan receiver idle. We required a 1 MiB transfer in three seconds to resume at position 15. The hosts, signed blocks, settings, timeout, controls and order within each route stayed the same. No two measured runs overlapped.

### Results by receiver

**The UK median was below 1% but the trial did not establish a bound on synchronization overhead.** The Japan route did not finish. All 24 completed peers reproduced the expected tip and stake root. We matched all 196,656 block arrivals to their signed headers and found the corresponding ledger push and valid candidate for every one. The source replayed the enabled chain at 25 accelerated epochs to recover the pool weights. The fixture has 71,511 synthetic payments and 65,058,449 body bytes per chain. It does not exercise mainnet scripts or a mainnet-sized UTxO set.

| Enabled vs designated disabled control | UK | Japan |
| --- | ---: | ---: |
| Complete rounds out of six | 6 | 2 |
| Median minimum round trip time | 112 ms | 167 ms |
| Paired synchronization change | −3.06%, +1.04%, −1.81%, −6.19%, +2.13%, +4.65% | +15.41%, −2.72% |
| Median absolute difference between disabled controls | 3.51% | 1.01% |
| Median extra traffic at the proxy | +0.70% | +0.69% |
| Median peak RSS change | +0.54% | +1.30% |
| Largest peak RSS increase | +2.99% | +2.59% |
| Median validation p99 change | +0.444 ms | +0.124 ms |
| Largest validation p99 increase | +3.169 ms | +0.358 ms |

The [UK results](readiness/fetch-timing/summary.json) show a median synchronization change of −0.38% against the designated control, +0.11% against the repeat and −0.70% against their mean. Three of six comparisons exceeded 1% against the designated control. Only one exceeded it against both controls. Two UK pairs exceeded 1 ms of extra p99 validation time. One pair on each route exceeded 2% extra peak RSS. The controls themselves differed by up to 20.31% in synchronization time. These results cannot justify a claim that commitments improve synchronization. The earlier 30-epoch replay used different code. We did not repeat live forging in this pilot.

#### Where the extra time appeared

We timestamped both directions immediately before the receiver proxy wrote each chunk. After the peer exited, we reconstructed BlockFetch messages across multiplexed segments and matched the signed header in every returned block to the requested range. The receiver's local clock also supplied the ledger events. The proxy kept the byte stream in its own memory until decoding. The reported peak RSS covers the node process only. The timing instrumentation and runtime event log were enabled in all three modes.

Each interval ends when the node reports a valid candidate. We split it into time before issuing the request, time still waiting for the required block and the time left after it was available. A pipelined fetch can finish while the node processes the preceding block. Only the portion after the previous candidate counts toward that interval. The final portion includes scheduling and queueing. Validation p99 measures a narrower interval from the first ledger push to a valid candidate. Runtime collection pauses can overlap any of these intervals.

In the UK the time after block availability increased in six of six pairs. The median increase was 483 ms per chain against the designated control and only 22 ms against the repeat. Median waiting time fell 454 ms against the designated control. These are separate paired medians and do not add up to a median total. The measurement leaves room for a receiver cost even when the total is flat.

In the first Japan round the enabled peer took 10.37 seconds longer. The split was +0.20 seconds before requests, +10.06 seconds awaiting blocks and +0.11 seconds after availability. In the second round the enabled peer finished 1.86 seconds sooner. Waiting fell by 2.19 seconds while time after availability grew by 0.13 seconds. The first trial also had 0.38 MB more TCP retransmissions and the second had 0.37 MB fewer. Two observations cannot distinguish a source delay, a transport problem or a change in request scheduling.

#### Failed attempts and cost

We recorded 28 attempts at 25 distinct positions in the 36-peer plan. There were 24 completions, three timeouts at 240 seconds and one exit with code 1. All failures occurred at the same disabled Japan position. The original controller discarded the error text for that exit. We recovered the start time and exit code from the controller log. Subsequent runs retain error details locally. There is no reliable diagnosis for that exit.

After reconnecting the tunnel, the last timed-out attempt advanced from 54 to 265 observed candidates over the sampled interval. Retransmitted bytes accounted for 19.87% of the change in TCP bytes sent during that interval. The [recovery observations](readiness/fetch-timing/recovery.json) include four final transfers through the same tunnel. Each moved 65,331 to 131,072 bytes in eight seconds. None met the condition for resuming. The remaining 11 positions in Japan were never started. The two complete rounds predate the stall and cannot represent the full route. The failure of a disabled peer also prevents attributing the stall to the commitment rule.

All three containers had swap disabled and reported no CPU throttling. The UK host recorded 26 page swap-ins across 13 peer timing windows. Those counters cover the entire machine. The two trials cost $0.955 in reported compute, storage and bandwidth charges across three temporary hosts. The source was in Texas. The receivers were in the UK and Japan. All three were deleted after export. These charges cover the pilot only. Monthly operator costs remain unmeasured.

### Reproduce the fetch measurements

Check the exported records from the research repository with the [Python dependencies](#reproduce-the-replay). The report reconstructs the transaction bodies, compares the headers and stake roots, checks the run order, and recomputes the timing summaries. The [attempt log](readiness/fetch-timing/attempts.json) includes failed attempts. Only a completed peer has an elapsed time.

```sh
folder=results/readiness/fetch-timing
(cd "$folder" && shasum -a 256 -c SHA256SUMS)
python3 readiness/fetch_report.py "$folder"
```

For a fresh pilot use the [Linux build prerequisites](#reproduce-the-linux-synchronization-trial). First build the new encoder and its scheduled producer. Build the node in the same project. The two modes must share a single node binary. Our source and both receivers ran Ubuntu 24.04 on x86-64 with GHC 9.6.7, Cabal 3.12.1.0 and `cardano-cli` 11.7.0.0. The [source](readiness/fetch-timing/source.json), [UK](readiness/fetch-timing/near.json) and [Japan](readiness/fetch-timing/far.json) records include the binary hashes and CPU assignments.

```sh
build=$(mktemp -d)
bash devnet/build.sh "$build" encoding-new
(
  cd "$build"
  opts=(--enable-optimization=1 --disable-benchmarks --disable-documentation
        --disable-library-profiling --disable-executable-profiling)
  cabal build exe:cardano-node "${opts[@]}"
  cp "$(cabal list-bin exe:cardano-node "${opts[@]}")" honest
)
node="$build/honest"
```

Follow the [three-host procedure](#reproduce-the-longer-three-host-trial) for the two fixed chains. Use `results/readiness/wan-long-sync/traffic.csv` and `results/readiness/weights.json` as the fixture. Keep one SSH tunnel from each receiver to the source with local forwards for the clock and the two sources. The source SSH server listens on port 22 inside the container. Use an isolated source with no other bulk transfers.

On each receiver put the following invocation in `receive.sh` in the SSH login directory. Set the absolute paths and the eight CPU IDs there. Run from the repository root. The first argument is the original schedule index.

```sh
python3 readiness/wan_long.py receive "$node" "$cli" \
  "$lab/shared" "$lab/cold" "$1" --cpus "${cpus[@]}" --trace-fetch
```

Use SSH aliases for the source and the two receivers on the controller. The controller reads Linux TCP counters with `ss` before and after each peer. It requires a unique existing connection with at least 8 MiB sent during that attempt. It exports only the changes in bytes sent and retransmitted. These include SSH overhead. No socket addresses or packet payloads are needed in the public records.

```sh
python3 readiness/fetch_driver.py "$sshconfig" attempts.json source near far
```

When the driver finishes, create `$lab/srv/done` on the source and wait for `source.json`. Copy the public files from each `cold` directory and `attempts.json` into a new directory under `results/readiness`. Do not copy the private workspace. Assemble the completed rows in collection order and run the verifier.

```sh
PYTHONPATH=readiness python3 - "$folder" <<'PY'
from pathlib import Path
import sys
from scheduled import read, write

folder = Path(sys.argv[1])
runs = []
for row in read(folder / "attempts.json"):
    if row["outcome"] == "complete":
        name = "{trial}-{role}-{mode}.json".format(**row)
        runs.append(read(folder / name))
write(folder / "runs.json", runs)
PY
python3 readiness/fetch_report.py "$folder" --write
```

The normal plan requires all 36 peers. The controller accepts `--route near` or `--route far` to resume a single route from the same attempt log. The published [recovery record](readiness/fetch-timing/recovery.json) documents the interruption specific to this run. The checker verifies the recorded failure sequence and the amended order separately. A new run should use the original plan.

[Back to the experiment index](#experiment-index)

## Full ledger replay with the fixed-width encoder

The [first Linux pilot](#optimized-linux-replay) still built a proof tree at the first block of every epoch. This follow-up asks how much the current transaction and stake computation adds to full validation of the same 638,103 blocks in epochs 640 through 669. It cannot measure network synchronization, header verification or forging. Historical blocks contain no such header field.

The [analyser](https://github.com/jtranq/ouroboros-consensus/commit/720ed9293cd3ebbc492c1de3488817c3ae55f910) uses the [fixed-width encoder](https://github.com/jtranq/cardano-ledger/tree/9c414333f2e89983ae17d399ba921d9fc4216f9a/experimental/commitments) and mirrors the private node's preparation schedule. The first block computes the active root from scratch. After validation the analyser takes up to 16 pools from the mark snapshot per block. It must promote the prepared root at all 29 subsequent transitions. A missing root stops this experiment. The node can recompute it. The replay uses the same binary and fixed-size output records in both modes. It requires the [independent reference checks](#analysis-and-reporting) for every enabled pass.

### Design fixed before measurement

Use one Linux host with an Intel Core Ultra 7 265K. Select CPUs 0 through 7 and one GHC capability. Run two 128-block checks against the original proof tree before measurement. Use eight consecutive pairs of fresh processes within a fixed rental budget. Four pair indices drawn without replacement start enabled, numbered 2, 4, 5 and 6 from zero. Retain every attempt and do not replace outliers. Report incomplete runs separately. The two previous pairs on a different CPU are excluded.

For this container require a zero swap limit and zero swap usage throughout the replay. Stop on a change in cgroup memory events or CPU throttling time. Also record host swap counters for every interval. Unlike the first pilot, continue collecting diagnostics if the host pages outside the container. Report both all pairs and the subset with no host paging in either arm. If any pair records host paging, the original whole-host condition remains unmet. Keep the original stop rules for failed runs, changed binaries and the time limit.

For each pair compute the change in replay time and peak RSS relative to its control. Subtract control validation p99 from enabled p99 using the [same timing definition](#analysis-and-reporting). Count individual misses at or above 1%, 2% and 1 ms respectively. Replay time is an offline comparison only. For each metric report the median and a one-sided upper confidence bound for the paired median using the exact sign test. With eight independent pairs and a common continuous distribution the seventh smallest change gives 247/256 coverage (96.48%). Fewer than five pairs give no finite 95% bound. Shared hardware and time trends can violate independence. These are exploratory bounds on one host. They cannot establish consistent performance across operators or bound individual worst cases.

### Reproduce the eight pairs

Follow the [pilot prerequisites](#reproduce-the-pilot) with fresh paths and choose equivalent physical cores for the host. Set `REPLAY_STOP_AT` to an absolute Unix time that leaves room for export and cleanup.

```sh
set -eu
build="$PWD/.work/encoder-build"
data="$PWD/.work/encoder-input"
run="$PWD/.work/encoder-run"
: "${REPLAY_STOP_AT:?Set the absolute replay cutoff in Unix seconds}"
JOBS=16 bash scripts/build.sh "$build" cloud-encoder
python3 readiness/fixtures.py "$data" --jobs 6
python3 readiness/archive.py "$data" --keep-from 8844
taskset -c 0-7 python3 readiness/pilot.py "$build/db-analyser" "$data" "$run" --encoder --deadline "$REPLAY_STOP_AT"
python3 readiness/pilot_timings.py "$run/results" --export-from "$run"
python3 readiness/pilot_timings.py "$run/results"
```

### Interrupted control and second protocol

The [first attempt](readiness/encoder-replay/stopped.json) stopped after the control. Its swap limit changed from `0` to `max`. Current cgroup swap usage was zero at both endpoints. The host read 74 pages from swap. The control took 2,482.2 seconds of replay time and 2,513.4 seconds including startup. There is no paired estimate. Keep this run separate.

The provider controls the read-only cgroup settings. For a fresh eight pairs on the same rental add `--track-paging` to the command above. Require zero swap in use at each endpoint and no increase in the kernel's cumulative cgroup `pswpin` or `pswpout` counters during any process. The counters must be available. Stop on a paging event, throttling or memory pressure. Keep reporting the swap limit, host activity and the sensitivity analysis. This second protocol can establish observed paging activity but cannot satisfy the first protocol's fixed swap setting. Repeat both warm-ups and the full preselected order with the same executable. The acceptance thresholds are unchanged.

### Encoder replay results

**All seven enabled passes reproduced the expected commitments. Three pairs exceeded the 2% peak memory limit.** In each enabled pass the analyser validated 638,103 blocks containing 5,570,192 transactions. Python checked every root and all 30 epoch digests against the [published sequences](readiness/0-on.csv). Stake inputs matched across all completed processes. The first active distribution matched the checkpoint and every positive pool balance matched the stake archive. This checks the commitment computation using ledger-supplied weights. It does not independently implement Cardano ledger rules.

The host stopped during the final enabled pass in epoch 663. It had written 505,869 commitment records. The [manifest](readiness/encoder-replay/pilot.json) retains `verified: false` because the eight-pair procedure never finished. We exported the files from the stopped disk and verified the complete pairs locally. The [paired report](readiness/encoder-replay/summary.json) excludes both the last control and the partial pass. The unpaired control completed in 2,525.2 seconds of replay time and reached 15.59 GB peak RSS. We also checked its block sequence and pool inputs.

| Pair | First process | Replay time | Validation p99 | Peak RSS |
| --- | --- | ---: | ---: | ---: |
| 0 | Control | +0.271% | +0.360 ms | −5.687% |
| 1 | Control | +0.126% | +0.249 ms | +4.938% |
| 2 | Enabled | +0.082% | +0.108 ms | +3.718% |
| 3 | Control | +0.189% | +0.315 ms | −4.920% |
| 4 | Enabled | +0.223% | +0.282 ms | +4.518% |
| 5 | Enabled | +0.512% | +0.266 ms | −2.397% |
| 6 | Enabled | −1.643% | −0.536 ms | −2.264% |
| Median | | +0.189% | +0.266 ms | −2.264% |

With seven pairs the [exploratory upper bounds](readiness/encoder-replay/bounds.json) are the largest observed changes, +0.512%, +0.360 ms and +4.938% respectively. The one-sided coverage for a fixed sample of seven would be 127/128 under the stated assumptions. The interruption left the order unbalanced. These observations from a single rental cannot establish the proposed production bounds. All 14 paired processes recorded zero cgroup paging, throttling and memory pressure events. Every pair recorded host swap reads. There is no subset without host paging.

Control peak RSS ranged from 15.16 to 16.94 GB. The largest control was 11.7% above the smallest. Total heap allocation rose 0.143% in each pair. Cumulative allocation counts all bytes allocated over a run, including freed objects. It cannot predict peak resident memory or establish that the encoder caused the observed peaks.

The first cold computation took 2.68 to 2.86 ms. All 203 later epoch transitions used a prepared root. The first commitment at each of those transitions took 0.040 to 0.263 ms including the transaction root. In epoch 660 the median validation p99 increase was 0.315 ms. The longest individual commitment timer anywhere in the replay was 45.08 ms.

Across the 210 individual epoch comparisons, three validation p99 increases reached 1 ms. All three occurred in epoch 667. In pairs 0, 1 and 4 the differences were 1.156, 1.118 and 1.772 ms. Recomputing both p99s with only the ledger timer for each block gave 1.092, 1.043 and 1.677 ms. The direct cost of computing the root cannot explain the whole difference. The ledger timer can still include indirect allocation effects and variation between processes. This breakdown was exploratory. The primary p99 covers the full 30 epochs.

### Check the interrupted replay

The [toolchain](readiness/encoder-replay/toolchain.txt) records both protocol revisions and the executable digest. The dependency versions, source hashes and flags matched the [earlier Linux build](readiness/linux/packages.csv). The [raw file digests](readiness/encoder-replay/raw.sha256) cover the second attempt including incomplete output. To verify the public timing archive, run the following from the repository root with the [replay dependencies](#reproduce-the-replay).

```sh
out=results/readiness/encoder-replay
(cd "$out" && shasum -a 256 -c SHA256SUMS)
python3 readiness/pilot_timings.py "$out" --interrupted
```

The checker requires all completed pairs in the original order. It verifies the epoch timing tables, the reference digests, the process comparisons and the bounds. It recomputes the diagnostic for each epoch that reached the validation limit. It cannot reconstruct the ledger from timings alone. With the raw analyser files and the original inputs, regenerate this comparison using `python3 readiness/readiness_report.py "$data" "$run" "$run/results" --rounds 7` followed by `python3 readiness/pilot_timings.py "$run/results" --export-from "$run" --interrupted`. For a fresh uninterrupted run use the full eight-pair procedure.

### Garbage collection in epoch 667

The three validation overruns in epoch 667 persisted when we removed the direct cost of computing the root. We used the [major collection counts](readiness/encoder-replay/major-gc.csv) from the same runs to check whether the delays clustered around garbage collection. The [analyser](https://github.com/jtranq/ouroboros-consensus/blob/720ed9293cd3ebbc492c1de3488817c3ae55f910/ouroboros-consensus-cardano/src/unstable-cardano-tools/Cardano/Tools/DBAnalyser/Analysis.hs#L649-L696) reads the counter before and after ledger validation. These markers cannot identify every collection in the process or the duration of concurrent work.

For each epoch and pair we marked a block when either process recorded a major collection. We removed the same slots in both runs and recalculated their p99s separately. Each window includes the marked block and up to the specified number of adjacent blocks within the epoch. Overlapping windows count once.

| Pair | Original | Marked blocks excluded | Also exclude 250 before | Also exclude 250 after |
| --- | ---: | ---: | ---: | ---: |
| 0 | +1.156 ms | +1.136 ms | +0.771 ms | +0.229 ms |
| 1 | +1.118 ms | +1.038 ms | +1.029 ms | +0.107 ms |
| 4 | +1.772 ms | +1.766 ms | +1.740 ms | +0.408 ms |

Across [all 210 comparisons](readiness/encoder-replay/gc-windows.csv), excluding the next 100 or 250 blocks left no increases of 1 ms or more. Excluding the next 500 introduced a miss of 1.088 ms in epoch 664. Removing blocks changes which observations determine p99. The windows were chosen after inspecting the data. **These results do not establish causation or change any acceptance result.** A follow-up could compare two identical controls and one enabled replay with recorded collection start and end times. That would show whether similar spikes occur when the commitment code is disabled in both runs.

Run `python3 readiness/replay_gc.py results/readiness/encoder-replay` to recompute the table from the published timings and collection markers. With the original analyser output, append `--extract-from "$run"` to verify the raw file hashes and regenerate both CSV files.

## Matched replays of epoch 667

How often do two identical processes disagree by as much as an enabled and a disabled process? The previous replay found all three epoch p99 overruns in epoch 667. This follow-up tests that specific workload with a different checkpoint and a host without swap. It cannot reproduce the heap history of a 30-epoch run.

Each process starts at [the last block of epoch 664](https://pub-b844360df4774bb092a2bb2043b888e5.r2.dev/mainnet/201916794.69bdf82718df550d6667f680ff7d2df7b02d24b5126146a78ccbe91afbe73e83.tar.zst) and validates 64,243 mainnet blocks containing 541,258 transactions. Epochs 665 and 666 warm up the heap and the stake cache. The main latency comparison covers all 21,517 blocks of epoch 667. Peak resident memory, maximum heap residency, cumulative allocation and replay time cover all three epochs. We retain latency results for the first two epochs as secondary measurements.

A and B run the same disabled mode. X enables the fixed-width encoder. All use one executable with the same runtime flags and [event markers](https://github.com/jtranq/ouroboros-consensus/commit/bd36227894aef623a5c8ff76690a540fc0081772). After two 128-block equivalence checks, run six rounds in the order `ABX XBA BXA AXB XAB BAX`. Each mode runs twice in each position. Require identical mainnet inputs and pool distributions. Check every enabled commitment against the independent computation and the earlier 30-epoch sequence. Reject a run with swap configured on the host, observed swap activity, CPU throttling or new memory events in the container.

For each round compare X with the arithmetic mean of the two controls. Report both individual comparisons and B against A to expose variation between identical runs. Use the nearest-rank p99 of each process's ledger time plus the commitment timer. Subtract the p99s in milliseconds. For process totals use percentage change from the control. Each round supplies one comparison. Individual blocks are not independent trials.

Keep **all blocks** in the main comparison. Separately, mark each ledger interval that intersects a recorded concurrent mark, synchronization or sweep phase of GHC's nonmoving collector. The markers bracket the ledger timer. The commitment timer runs separately afterward. Remove the union of marked slots across A, B and X from all three series and recompute their p99s. This sensitivity check cannot establish causation or change any acceptance result. Tracing itself can affect performance. These replays do not measure live synchronization or forging.

### Repeat the matched replays

Use the [replay dependencies](#reproduce-the-replay), GHC 9.6.7 and a Linux host with swap disabled. Use a fresh directory and select available cores of the same type. The example allows five hours after input preparation. The script stops if the deadline expires.

```sh
work=$PWD/.work/matched
JOBS=16 bash scripts/build.sh "$work/build" gc-trace
python3 readiness/gc_trial.py "$work/data" --prepare
python3 readiness/archive.py "$work/data" --first 665 --end 668 --keep-from 9344
taskset -c 0-7 python3 readiness/gc_trial.py "$work/data" \
  --binary "$work/build/db-analyser" --out "$work/run" \
  --deadline "$(( $(date +%s) + 18000 ))"
python3 readiness/gc_report.py "$work/run/results" --create
```

### Reading the collector events

The first attempt exposed an event reader error during the disabled control. GHC 9.6.7 emits nested synchronization markers in [the collector](https://github.com/ghc/ghc/blob/ghc-9.6.7-release/rts/sm/NonMovingMark.c#L349-L356) and [the statistics code](https://github.com/ghc/ghc/blob/ghc-9.6.7-release/rts/Stats.c#L326-L350). A [mark pass that exhausts its budget](https://github.com/ghc/ghc/blob/ghc-9.6.7-release/rts/sm/NonMovingMark.c#L1787-L1798) can return without a corresponding end marker [during synchronization](https://github.com/ghc/ghc/blob/ghc-9.6.7-release/rts/sm/NonMoving.c#L954-L969). The reader keeps the outer synchronization interval and ignores the marks it contains. This preserves their union without estimating any end times. Unmatched intervals outside synchronization remain errors. The trial restarts from the two warm-ups with the same executable, order and analysis plan. The interrupted attempt is excluded from all six comparisons.

### Partial results for epoch 667

**One of six planned rounds completed.** The trial ended early at the researcher's request during control `1-B`. Both enabled passes matched all 64,243 reference commitments. The [second enabled pass](readiness/gc-trial/trial.json) had no completed control in its round and contributes to no comparison. The [earlier interrupted attempt](readiness/gc-trial/interrupted.json) was checked separately after correcting the event reader.

| Measure | Disabled A | Disabled B | Enabled X | X versus control average |
| --- | ---: | ---: | ---: | ---: |
| Epoch 667 validation p99 | 25.236 ms | 25.008 ms | 25.283 ms | +0.160 ms |
| Same slots outside concurrent collection | 24.300 ms | 24.260 ms | 24.500 ms | +0.220 ms |
| Replay time across three epochs | 298.031 s | 296.924 s | 298.234 s | +0.254% |
| Peak resident memory | 13.014 GB | 13.328 GB | 12.638 GB | −4.047% |

Concurrent collection overlapped 337, 851 and 734 ledger intervals respectively. Removing their union left 19,595 of 21,517 slots. The unfiltered p99 increase was smaller than the 0.228 ms difference between identical controls. Peak resident memory differed by 2.41% between controls, exceeding the proposed 2% margin even with commitments disabled in both processes. The enabled process allocated 0.116% more heap cumulatively. One round cannot establish a memory saving, explain the earlier overruns or bound production performance.

The [summary](readiness/gc-trial/summary.json) includes all three epochs. The [build record](readiness/gc-trial/toolchain.txt) identifies the executable. All 419 package entries matched the [previous Linux build](readiness/linux/packages.csv). Each completed pass was rechecked locally against the original archive and the [raw file hashes](readiness/gc-trial/raw.sha256). To recompute the comparisons from the published timings, run the following commands. The checker requires explicit interrupted mode for this partial dataset.

```sh
out=results/readiness/gc-trial
(cd "$out" && shasum -a 256 -c SHA256SUMS)
python3 readiness/gc_report.py "$out" --interrupted
```

## Integrated node pilot

### Comparison fixed before measurement

Compare the [integrated node](../review/implementation.md#integrated-comparison) with the unmodified upstream sources. Use three arms. The upstream binary and the disabled candidate process the same legacy network. The enabled candidate processes a private network with the extra signed commitment. The primary comparison is enabled versus upstream. Also report disabled versus upstream and enabled versus disabled. Retain all attempts and report partial rounds separately.

Use one Linux guest with swap disabled. Record guest swap totals, paging and CPU steal counters around each run. Reject a round with guest paging or incorrect endpoints. The VM cannot establish exclusive physical cores or visibility into host paging. Use each permutation of the three arms once per workload. Keep each complete round together when computing percentage changes, p99 differences and threshold misses. Report medians and individual results. Six rounds on one VM cannot meet the [production evidence requirements](#analysis-and-reporting).

For cold synchronization, start each receiver with an empty database. Reconstruct both signed chains from the [retained receiver workload](readiness/fetch-timing). Check the 8,194 headers, 71,511 payments, 25 accelerated epochs and final active stake. Use a 100 Mbit/s loopback link with 90.84 ms round trip and 0.17 ms one-way jitter. Measure the interval from first proxy read to final validated candidate and the receiver process peak RSS. Record traffic, CPU time and the interval from ledger push to validation for blocks with both events. Report coverage because the node can validate several blocks together.

For live production, use one producer and two relays with the same short link and a second 209.39 ms link with 2.53 ms jitter. Use the first 128 demand batches and the same 2,875 initial pool weights in every run. Check payment order, roots and adoption by both relays. Report forging and relay validation p99 and process peak RSS by role. Block slots and transaction placement can vary. These are synthetic payments on a small UTxO set. The trial does not measure mainnet script execution.

### Integrated environment and cost

We used one Vast.ai Linux VM for about 82 minutes including source builds, measurements, recovery checks and export. The charge was **US$0.26** at the observed rate. The provider reported $0.234 for compute, $0.027 for storage and $0.000 for transfer at its displayed precision. We destroyed the VM after checking all 45 exported files against their checksums. This covers the pilot alone.

The guest reported 11 virtual CPUs on a Xeon W-2133 and 48 GiB of RAM. Swap was disabled. Guest page-in and page-out counts for swap were zero throughout the 36 measurements. Reported CPU steal was below 0.013% in each interval. These guest counters cannot establish exclusive physical cores or rule out paging by the host. All nodes shared one machine. The proxy parameters came from earlier network trials.

Both node builds resolved the same 678 Cabal components, versions and flags. The [candidate](../review/implementation.md#integrated-comparison) added only the commitment library to the build plan. The [live inventory](readiness/integrated/live/summary.json) lists the same top-level database entries in all three configurations. The inventory checks for new entries. It does not measure changes within a store. Each enabled header still adds 34 bytes and these runs exclude proof serving.

### Integrated cold synchronization

All 18 receivers reproduced the correct tip and final active stake. Every block had both validation timestamps in all runs. The [timelines and resource readings](readiness/integrated/sync) cover 147,492 observations of the same 8,194 block positions. The [summary](readiness/integrated/sync/summary.json) includes each arm and all three contrasts. The table shows the change from upstream to enabled. Rounds follow execution order.

| Metric | 1 | 2 | 3 | 4 | 5 | 6 | Median | Misses |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Sync time (%) | +2.270 | +0.099 | +0.130 | −0.539 | +0.410 | −0.307 | +0.115 | 1/6 |
| Validation p99 (ms) | −0.285 | −1.371 | +0.275 | +0.955 | +2.349 | −1.657 | −0.005 | 1/6 |
| Peak RSS (%) | +2.468 | +5.639 | +5.654 | −2.830 | −0.078 | −0.042 | +1.213 | 3/6 |

The median receiver CPU increase was 0.28%. Traffic across both directions rose 0.70% at the median. Headers accounted for 278,596 extra bytes in each signed chain. The measured traffic includes both header announcements and fetched blocks. The second upstream run recorded a proxy write 193 ms late. All runs remain in the table.

The disabled candidate differed from upstream by +0.044% in median sync time, −0.587 ms in validation p99 and +0.141% in peak RSS. It also exceeded the validation and memory limits once each. Enabling the rule in that same binary added 0.133%, 0.4165 ms and 1.945% at the median respectively. The three separate comparisons cannot identify which allocations caused a peak. The median changes do not add because the comparisons are paired before taking medians.

An untimed setup check with the release binary timed out after 30 seconds during initial chain selection. The source had to open all 8,194 blocks in one volatile file. We allowed 180 seconds and a 4 GiB heap for the two sources. All measured receivers started empty with a 512 MiB heap limit. Source startup falls outside the measured interval.

### Integrated live production

All 18 runs delivered the same 1,579 signed payments in order. The producer and both relays agreed on the measured chain in each run. All 2,340 blocks had a forging interval and both relay validation intervals. The [raw observations](readiness/integrated/live) include the signed headers, payment bytes and initial stake weights. The table shows [paired changes](readiness/integrated/live/summary.json) from upstream to enabled. Positive changes are slower or use more memory.

| Metric | 1 | 2 | 3 | 4 | 5 | 6 | Median | Misses |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Forging p99 (ms) | +1.606 | +0.899 | +1.127 | −0.378 | +0.999 | +1.449 | +1.063 | 3/6 |
| Near relay validation p99 (ms) | −7.915 | −14.626 | +13.006 | +0.901 | −2.121 | −19.845 | −5.018 | 1/6 |
| Far relay validation p99 (ms) | −10.837 | −4.364 | −5.429 | +2.617 | +8.460 | −25.914 | −4.8965 | 2/6 |
| Producer peak RSS (%) | +0.236 | +0.656 | +0.206 | +13.925 | +11.987 | −11.463 | +0.446 | 2/6 |
| Near relay peak RSS (%) | +0.039 | +0.399 | −0.251 | +9.596 | +5.758 | −7.794 | +0.219 | 2/6 |
| Far relay peak RSS (%) | −0.352 | −0.505 | −0.399 | +1.049 | +4.873 | −7.532 | −0.376 | 1/6 |

The median forging increase exceeded the 1 ms target. The disabled candidate added 0.2705 ms against upstream at the median. Enabling the rule added 0.819 ms against disabled. We timed forging from the mempool snapshot event to the forged block event. We timed validation from the start of the ledger push to the valid candidate event. In each 130-block run the second slowest block determines p99. The same payments landed in different blocks. All live samples were in epoch zero. Use the cold runs for epoch crossings.

Validation varied sharply in both directions. The far proxy recorded a write 68 ms late in the third upstream run and 769 ms late in the fifth enabled run. The near proxy recorded a write 837 ms late in the sixth disabled run. We retained all three. These are maximum write delays over whole runs. They do not identify which validation intervals were affected.

Peak memory varied even with commitments disabled. The disabled producer exceeded the upstream peak by 11.35% at the median. The enabled producer exceeded it by 0.45%. In the two enabled runs that missed the producer memory limit, the runtime reported 101 and 106 MiB in use against upstream readings of 78 and 79 MiB. The upstream runtime itself reached 105 MiB in round six. These observations warrant matching the exact block bodies and allocation traces before attributing the differences to commitment computation.

### Integrated recovery

On the same candidate the validator rejected a missing root and a signed root for the wrong network at height zero. It adopted no blocks from either producer. A relay restored a snapshot at restart and advanced from height 35 to 47. In a separate test the short branch discarded 15 blocks after both branches crossed slot 800. See the [rejection and restart record](readiness/integrated/scenarios.json).

In [three further trials](readiness/integrated/divergence.json) only the losing branch included a payment that changed active stake by 100 ADA two epochs later. After discarding 60, 72 and 67 blocks respectively, the node recovered the winning tip and stake root. Both still matched after restart in every trial. The runs used three pools and one payment. They establish recovery on these fixtures. Recovery under mainnet-scale load remains open.

The integrated commitment library passed its unit tests and all 76 cross-language requests on the local machine. On Linux the commitment tests and all 11 protocol examples passed. The [review checker](../scripts/check_review.py) verifies the retained rejection, rollback and restart outcomes. Repeating the actual node interactions requires the commands below.

### Reproduce the integrated pilot

Use a fresh x86-64 Linux environment with guest swap disabled and CPU IDs 0 through 8 available. The pilot used 11 virtual CPUs and 48 GiB RAM. Each node uses two virtual CPUs. The proxies and driver use separate CPUs. Keep paths short for Unix sockets. Use Python 3.11 with [the pinned packages](../requirements.txt), GHC 9.6.7, Cabal 3.12.1.0 and the [native prerequisites](#build-and-acquire-the-fixture). We used Cardano libsodium at `dbb48cce5429cb6585c9034f002568964f1ce567`, secp256k1 0.6.0 and BLST 0.3.14. Install `protoc`, the Snappy and liburing development files and `taskset`. Use `cardano-cli` 11.7.0.0 from [node release 11.2.4](https://github.com/IntersectMBO/cardano-node/releases/tag/11.2.4).

The [build script](../devnet/build.sh) checks out the pinned revisions. For the rental we transferred Git archives of the selected source directories and the same project files. A binary built without Git metadata can report a different revision string. Both arms use `-O1` with the same Cabal options. Before starting, the runner checks that both plans agree on toolchain, component names, versions and flags except for the candidate library. It records executable hashes. The public genesis files and signed chains suffice for cold sync. Live trials create fresh keys and signatures.

```bash
base="$PWD/.work/pilot"
cli=$(command -v cardano-cli)
export JOBS=10
bash devnet/build.sh "$base/upstream" upstream
bash devnet/build.sh "$base/integrated" integrated --negative
out="$base/results"
for task in sync live
do
  python3 readiness/integrated.py "$task" "$base/upstream" "$base/integrated" \
    "$cli" "$base/work" "$out/$task"
done
cp results/readiness/integrated/genesis.cbor.gz "$out/"
python3 readiness/integrated_report.py "$out" --export
```

The separate `incompatible` producer signs a root for the wrong network. Only the rejection test uses it. On the rental we built it after the timed runs. To repeat the small recovery checks use the same candidate and upstream binaries.

```bash
python3 devnet/scenarios.py "$base/integrated/honest" "$cli" \
  "$base/upstream/honest" "$base/integrated/incompatible" "$out"
python3 readiness/divergence.py "$base/integrated/honest" "$cli" "$out" --rounds 3
```

For each run the driver exports timestamps or intervals, resource readings, link counters and endpoints. Each summary includes per-round values for all three comparisons. Positive changes mean higher cost. The p99 uses nearest rank within one run. Subtract the matching control's p99 in milliseconds. For elapsed time and RSS use the percentage change from that round's control. Keep ties with the threshold as misses. Entries without both validation timestamps contribute no duration. The archive checker reconstructs block bodies, checks payment signatures and recomputes roots from the recorded weights. It checks header hashes and chain continuity. It relies on the nodes for KES validation and the ledger state.

## Forging latency investigation

### Design before the fixed-body runs

In the [live pilot](#integrated-live-production) the first enabled block was empty and was the slowest forge in each of six runs. The second slowest determines p99 over 130 blocks. Omitting the first observation changes the enabled versus upstream median p99 difference from +1.063 ms to +0.1665 ms. This is a retrospective sensitivity check. The original p99 and its three misses still count.

To separate startup work from differences in transaction placement, reforge all 18 observed layouts. Each contains the same 1,579 previously signed payments distributed across 130 blocks. Run upstream, the candidate disabled and the candidate enabled as separate processes for every layout. Use all six orders three times per condition. Keep the original transaction order, body hashes and sizes. Generate new block keys and use deterministic slots 42 apart in epoch zero. Run the same [synthesizer instrumentation](https://github.com/jtranq/ouroboros-consensus/compare/88ae3dbc203891130b77247d9efd0f5606da1533...644b70988e41f6ec03fc03487af5f25f8f7bd50a) with both builds.

Use three conditions. Start from genesis with the original 2,875 weights. Repeat after one extra empty block to populate the active stake cache. Retain that extra block separately and compare the same 130 bodies. Finally start from genesis with the same total stake assigned to one pool. This changes the genesis distribution and ledger footprint. It is a diagnostic for work that scales with pool count.

Record time from entry into forging through evaluation of the signed header hash. Bracket it with the forging thread's allocation counter and process-wide collection counts and elapsed GC time. Keep all measurements, including paging and collection overlap. Compare the first empty block, the full 130-block p99 and allocations on matched bodies. Report differences within each layout before summarizing across layouts. These are repeated arrangements of one payment stream on a shared Mac. The synthesizer omits the live mempool, network and tracing path. It cannot establish a deployment bound or replace the live results.

### Fixed-body results

**The first active stake root accounts for most of the extra work on the first empty block.** The [forger](https://github.com/jtranq/ouroboros-consensus/blob/24107227a664a68e50d61e3b8fb04f9f7fb6aa8a/ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Ledger/Forge.hs) needs this root before signing. When the current epoch has no cached root, [the implementation](https://github.com/jtranq/ouroboros-consensus/blob/24107227a664a68e50d61e3b8fb04f9f7fb6aa8a/ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Ledger/Commitment.hs#L99-L117) traverses the active pool distribution. Subsequent blocks can reuse that root. There were no transactions on the first block in any layout.

All 162 processes completed. The [measurements](readiness/forging) cover 21,114 blocks including 54 extra prefix blocks. Each row compares enabled with upstream on the same 18 layouts. Times and thread allocations are medians of paired differences. The p99 column uses all 130 original bodies per process.

| Condition | Extra time on first original block | Extra bytes allocated on that block | Extra forging p99 | Pairs at or above 1 ms |
| --- | ---: | ---: | ---: | ---: |
| Cold, 2,875 pools | +2.861 ms | +4,353,048 | +0.347 ms | 2/18 |
| After one extra empty block, 2,875 pools | +0.0195 ms | +3,472 | +0.1875 ms | 0/18 |
| Cold, one pool | +0.012 ms | +8,008 | +0.1395 ms | 0/18 |

The extra empty block itself took 3.0705 ms to forge at the enabled median. It moved the startup cost earlier. The full distribution added 2.790 to 3.001 ms to the first cold forge in every layout. The same binary with commitments disabled differed from upstream by −0.0075 ms at the median. No collection overlapped a cold first forge. In both cold p99 misses the first block was the second slowest and therefore determined p99.

The [live result](#integrated-live-production) has a different explanation at the percentile boundary. The first enabled block took 5.550 to 13.172 ms and was always the slowest. It occupied the highest rank, so the slowest remaining block determined p99. The cold block was never itself the live p99 observation. Both this rank effect and differences in the subsequent blocks matter.

After the first block, median extra time on matched bodies rose from 4 µs for empty blocks to 9 µs for 1 to 9 transactions, 24 µs for 10 to 99 and 159.5 µs for 100 or more. These descriptive groups pool observations across layouts. The largest group by transaction count contains only 48 blocks. See the [summary](readiness/forging/summary.json) for individual comparisons, allocation differences and collection counts.

**Limits.** This local Apple M5 trial used no rental. System swap counters changed in 81 processes. At least one process in every cold enabled versus upstream pair recorded system swap activity. The counters cannot attribute paging to the node or to a particular block. We kept all runs. Four candidate setup checks during compilation are outside the timed design. The test covers genesis in epoch zero. It does not measure a restart from a mainnet snapshot, normal epoch transitions or production latency.

The next experiment should prepare the active root from the selected ledger state before the first signing opportunity. Bind it to that branch and epoch. Preserve the existing derivation on a cache miss and measure the work shifted to startup, including restart and rollback. Repeat the full live comparison with the first block included and keep the original 1 ms limit.

### Reproduce the forging investigation

For the retained comparisons install the [Python dependencies](../requirements.txt) and run `python3 scripts/check_review.py --evidence forging`. For fresh runs use the [integrated build prerequisites](#reproduce-the-integrated-pilot). No full node, external chain data or rental is needed. On macOS set `VRF_ARCHIVE` to the VRF-enabled libsodium static archive if required by the linker.

```bash
base="$PWD/.work/forge-check"
export JOBS=3
bash devnet/build.sh "$base/control" upstream-forge
bash devnet/build.sh "$base/probe" integrated-forge
python3 readiness/forge_replay.py "$base/control" "$base/probe" \
  "$(command -v cardano-cli)" "$base/work" "$base/results"
python3 readiness/forge_report.py "$base/results" --export
```

The [runner](../readiness/forge_replay.py) uses the first payment to restore its initial balance and address. The [archived inputs](readiness/integrated/live) provide the payment witnesses and the original signed body sizes and hashes. A fresh pool key replaces the original producer. Both builds use the same generated keys, genesis parameters and block schedule within each comparison. Network magic selects the private rule. Each process uses GHC options `-N2 -M512m -T -s`. ChainDB must adopt every forged block.

The runner checks the actual blocks in each database before discarding it. It retains the header sequence digest, tip, body hash sequence digest, supplied commitments and per-block measurements. The timing columns in `runs.cbor.gz` are forging time in ns, thread allocations in bytes, collection count, major collection count and elapsed collection time in ns. The collection counters cover a slightly wider interval than the timer. The [checker](../readiness/forge_report.py) verifies the execution order, ledger weights, payments, body digests, commitments and agreement between both legacy header sequences. It cannot independently remeasure the clocks or verify the new signatures from the digests.

## Preparing the active stake root

### Design fixed before live measurement

Can a producer avoid building the entire active stake tree while forging its first block? The [revised implementation](../review/implementation.md#preparing-active-stake-before-forging) computes the digest when the node receives its initial ledger state or reads a snapshot. A faster forging interval could simply move work into startup. Report both intervals.

Repeat the [live workload](#comparison-fixed-before-measurement) on one Linux guest with swap disabled. Use the same source revisions for the node and ledger as in the integrated pilot. Measure four configurations in each of six rounds.

| Archive label | Build | Rule |
| --- | --- | --- |
| `upstream` | `upstream` | Original header |
| `disabled` | `primed` | Original header |
| `previous` | `integrated` | Commitments enabled |
| `enabled` | `primed` | Commitments enabled |

Keep the relative order of the original three configurations and insert the previous enabled build at [fixed positions](../readiness/integrated.py). Each configuration precedes each other configuration three times. Use the same 2,875 pool weights and 128 batches of payments for all 24 runs. Keep all 130 blocks in each run including the empty first block. Transactions can land in different blocks as the leader schedule varies.

The primary comparison remains enabled against upstream. Compute nearest-rank p99 from the producer's mempool snapshot to its forged-block event within each run. Subtract the same round's control p99. Also compare each relay's validation p99 and each process's peak RSS. Count differences at or above 1 ms and 2% respectively as misses. Report individual rounds and medians. Six rounds on one guest cannot establish production confidence bounds.

Use enabled against previous to evaluate the code change on the same machine. Report first-block forging, time from the scheduled slot to the forged block, and time from starting the trial configuration to the producer opening its database. That last interval includes writing genesis files and starting the process. It excludes any wait for the scheduled genesis time. Recorded times come from the guest clock. These diagnostics cannot isolate hashing from startup work or scheduling delays.

Separately reconstruct the signed 8,194-block chain from the [archived receiver workload](readiness/fetch-timing). Let the previous build write a snapshot. Restart both enabled builds from independent copies of the same database in four alternating pairs. Time database opening, require replay from the same ancestor and check the recovered tip and active stake. Repeat the invalid-header, epoch rollback and three stake-changing fork tests on the revised binary.

### Live results after preparing stake

**The revised producer added less than 1 ms to forging p99 in all six comparisons with upstream.** The median increase in forging p99 was 0.0635 ms. The largest increase was 0.403 ms. Every run included the first block. The previous build missed once on this host and three times in the [earlier pilot](#integrated-live-production). Compare the two enabled builds on this host to assess the effect of the change.

Each column below compares the revised node with upstream in one round. A positive value means extra time or memory. The [measurements](readiness/primed/live/summary.json) include the other comparisons, absolute readings and sample counts.

| Metric | 1 | 2 | 3 | 4 | 5 | 6 | Median | Misses |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Forging p99 (ms) | +0.217 | +0.016 | +0.403 | −0.202 | −0.283 | +0.111 | +0.0635 | 0 |
| Near relay validation p99 (ms) | −2.016 | −2.360 | −12.315 | −22.957 | +3.962 | +3.084 | −2.188 | 2 |
| Far relay validation p99 (ms) | −0.287 | −3.619 | +6.087 | −14.454 | +2.167 | +11.839 | +0.940 | 3 |
| Producer peak RSS (%) | −1.24 | −0.44 | −11.59 | −10.43 | −1.17 | −3.81 | −2.52 | 0 |
| Near relay peak RSS (%) | +0.42 | +0.02 | −8.62 | −10.05 | +0.19 | −0.68 | −0.33 | 0 |
| Far relay peak RSS (%) | +0.64 | +1.65 | −8.23 | −10.86 | −3.82 | −0.51 | −2.16 | 0 |

The 24 runs yielded 3,120 forging intervals and 3,120 validation intervals per relay. Each chain included the same 1,579 payments. The [checker](../readiness/primed_report.py) reconstructed the bodies and recomputed the commitments for all 1,560 enabled headers from the two versions. The node checked KES signatures. Each run had one producer, 2,875 pool weights and simulated links of 90.84 and 209.39 ms round trip. These short runs covered epoch zero. They used synthetic payments without mainnet UTxO or script loads.

#### Where the time went

The first block took 2.416 to 4.563 ms to forge on the previous build and 0.121 to 0.309 ms on the revised build. Across matched rounds the first forge fell by a median of 2.870 ms. Time from its scheduled slot to the forged block fell by a median of 2.477 ms. Both fell in every pair. Forging p99 improved in five of six pairs against the previous build, with a median reduction of 0.240 ms.

Startup from configuration to database opening took a median of 33.270 ms longer than the previous build. Differences ranged from −58.904 to +119.986 ms. This broad interval includes process startup and genesis preparation. It cannot isolate the cost of hashing. Across all blocks, p99 from scheduled slot to forged block rose by a median of 0.0045 ms against upstream. That wider interval rose by 2.241 and 7.165 ms in two rounds. A producer can still be late even when the forging interval is short.

Relay validation remains unresolved. With commitments disabled the near relay still missed the limit in three rounds against upstream. The far relay missed once. Peak RSS rose by more than 2% once per process in that comparison. The enabled runs used the same top-level database entries as upstream. These samples cannot establish a memory saving, a bound on total database growth or the cause of the relay delays.

The [Linux guest](readiness/primed/live/host.json) reported 10 virtual CPUs on an AMD Ryzen 9 5950X and 32 GiB RAM. The three builds shared 678 components with the same flags. The two modified builds added the same commitment package. Guest swap was disabled. Recorded CPU steal ranged from zero to 0.535%. The VM provided no guarantee of physical isolation. This trial did not measure cold synchronization or repeat the 30-epoch replay.

The Vast.ai rental lasted about 69 minutes at US$0.075 per hour including storage. It cost about **US$0.09** for the three builds, measurements, recovery checks and export. This is the cost of one pilot on a shared host. It excludes local development and the original cost of collecting the inputs.

### Recovery after preparing stake

The [revised validator](readiness/primed/scenarios.json) rejected the first block with a missing commitment and the first signed block with the wrong commitment. It resumed from a ledger snapshot and switched branches across an epoch boundary after rolling back 21 blocks. On [three competing histories](readiness/primed/divergence.json), it rolled back 49, 61 and 68 blocks. Each switch removed a payment that changed active stake by 100 ADA. The winning stake root matched again after restart.

The first attempt to compare database opening failed the recovery check before completing a pair. The previous node had reached the expected tip when the driver stopped it. A diagnostic run showed that the snapshot finished writing about three seconds after the tip became queryable. The [driver](../readiness/primed_restore.py) now waits for the completed write. It rejects fallback to genesis. The live measurements were already complete and were kept unchanged.

All [eight restarts](readiness/primed/restore.json) then used the same previous-build snapshot with 701 blocks remaining to the tip. Both versions restored the expected tip and active stake root. The revised node's database opening time changed by +118.553, +224.746, +24.125 and −209.598 ms. The median paired increase was 71.339 ms. These timings cover opening the database and recovering the chain. Four pairs from one snapshot cannot establish a production restart bound.

### Reproduce the live comparison

Use the [integrated pilot prerequisites](#reproduce-the-integrated-pilot). The `--negative` option builds a separate invalid producer. The timed runs use only the three `honest` binaries. Keep the working path short enough for Unix sockets.

```bash
base="$PWD/.work/prime"
cli=$(command -v cardano-cli)
out="$base/results"
bash devnet/build.sh "$base/upstream" upstream
bash devnet/build.sh "$base/integrated" integrated
bash devnet/build.sh "$base/primed" primed --negative
python3 readiness/integrated.py live "$base/upstream" "$base/primed" \
  "$cli" "$base/work" "$out/live" --previous "$base/integrated"
python3 readiness/primed_report.py "$out/live" --export
python3 readiness/primed_restore.py "$out" --run \
  "$base/integrated/honest" "$base/primed/honest" "$cli"
python3 devnet/scenarios.py "$base/primed/honest" "$cli" \
  "$base/upstream/honest" "$base/primed/incompatible" "$out"
python3 readiness/divergence.py "$base/primed/honest" "$cli" "$out" --rounds 3
```

## Relay validation with matched blocks

### Design before measurement

The [live trial](#live-results-after-preparing-stake) missed the validation target in five of twelve route comparisons. The producer did not always include the same payments at the same heights. The first question is whether those misses persist when the relays receive the same work.

Reconstruct all 24 live layouts from the archived payment bytes and slots. Give a disposable producer every slot by changing the private active slot coefficient from 0.99 to 1. Change the security parameter from 700 to 707 to preserve which blocks fall before, during and after the reward update window. Check both thresholds on every original slot. Preserve the 2,875 weights, epoch length, transaction order and block bodies. The producer keys, genesis, signatures and block hashes change. The enabled chain has the extra header field. All three controls use the same signed legacy blocks.

Use one Linux VM with guest swap disabled. Pin each process to the same two virtual CPUs. Start a fresh ChainDB per process. Submit one decoded block at a time and wait for the expected tip. Time the first ledger push through the valid candidate event with the same GHC event clock in every build. This excludes network transport, block decoding, queueing before the push and startup. Retain every interval including collections. No relay competes with a producer or another relay in this test.

For each layout run four balanced orders of upstream, an identical upstream repeat, the revised binary with commitments disabled and the same binary with commitments enabled. Balance position and immediate predecessor within each layout. Each of the 24 permutations occurs once per pass across layouts. Compute nearest-rank p99 within each process (second slowest of 130 blocks). Subtract upstream from enabled within each pass. Report the median, maximum and count at or above 1 ms for all 96 differences and for the 24 medians of four. Also compare repeat and disabled against upstream and enabled against disabled. Keep negative differences. Repetitions on one host are dependent. No production confidence bound or acceptance claim follows from them.

Use a separate instrumented build for four more runs per layout. Test both roots, neither, transactions alone and stake alone. A missing child in a single-tree test is 32 zero bytes. Record commitment phases, ledger application, forced reward completion, garbage collection overlap and thread allocations. Report the marked time separately from the whole interval. A collection that overlaps a phase does not establish its cause.

Finally use the six upstream payment layouts. Fix the first 129 blocks at 42-slot intervals starting at zero. Compare the last block at the reward deadline (slot 5,656) and one slot later with the same signed prefix. Alternate order across layouts and test both disabled and enabled. Report the change in that block's time separately from p99.

### What differed in the live trial

In each round the enabled and upstream producers received the same 1,579 payments. Only 93 to 102 of 130 heights had the same body hash. The second slowest block had a different body in ten of twelve route comparisons. In round six both routes instead selected the same 201-payment body at height 89. Even there the slots and preceding histories differed. Validation p99 increased by 3.084 ms on the near route and 11.839 ms on the far route.

Eleven of the 24 live chains crossed the reward deadline. The first block after it was the slowest in 17 of those 22 relay traces and second slowest in five. Neither side crossed the deadline in rounds five and six. Those rounds account for four of the five misses. The live logs identify slots and elapsed times. They cannot tell us which work the runtime performed during the interval.

### Matched relay results

**The median increase in validation p99 was 0.071 ms. The revised build missed the 1 ms target in 30 of 96 pairs.** Rerunning the identical upstream binary on the same signed blocks also produced increases of at least 1 ms in 26 pairs. This makes a single short comparison difficult to interpret. It leaves open the possibility of a real regression.

The [record](readiness/relay/summary.json) contains 384 primary runs, 96 instrumented runs and 24 deadline tests. All 504 finished. Each contributed 130 validation intervals for a total of 65,520. Each entry below is the first measurement minus the second. The final columns summarize the 24 layout medians.

| Validation p99 | Median of 96 (ms) | Range (ms) | ≥1 ms | Median of 24 (ms) | Maximum (ms) | ≥1 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Enabled minus upstream | +0.071 | −10.183 to +9.675 | 30/96 | −0.080 | +3.750 | 7/24 |
| Upstream repeat minus upstream | +0.158 | −7.679 to +9.540 | 26/96 | +0.174 | +2.656 | 4/24 |
| Disabled minus upstream | +0.097 | −6.477 to +8.332 | 32/96 | +0.195 | +2.172 | 6/24 |
| Enabled minus disabled | −0.088 | −6.424 to +6.941 | 26/96 | −0.048 | +2.852 | 5/24 |

![Four paired differences per layout, comparing enabled validation and a second upstream run with the same upstream baseline](figures/relay.svg)

Even with the same bodies and slots, different heights determined p99 in 32 of 96 enabled comparisons and 21 of 96 upstream repeats. For the upstream layout from round four, the enabled build missed in all four comparisons. The plotted ranges show repetitions on one host. They are not confidence intervals.

#### Allocation and garbage collection

Enabling commitments in the same binary increased the bytes allocated on the validation thread in **all 96 pairs**. The median increase was 6,803,064 bytes per 130 blocks, about 52.3 kB per block or 2.33%. Against upstream the median increase was 6,888,964 bytes (2.36%). The identical upstream repeats had a median difference of zero bytes. Allocation measures the total bytes requested during these intervals. The 2% memory criterion applies to peak resident memory.

In 20 of the 30 misses against upstream the enabled p99 block overlapped at least 1 ms of garbage collection. In ten of those 30 the overlap exceeded that of the upstream p99 block by at least 1 ms. A collection may reclaim objects allocated much earlier. The observations do not identify which allocation triggered a pause.

#### Instrumented validation

Each diagnostic mode covered 3,120 blocks. Marked time sums transaction hashing, active root lookup, combining the two children and preparing the next stake root where applicable. These pooled percentiles describe work inside a validation. The acceptance metric compares the p99 of the whole validation in separate processes.

| Trees computed | Marked p99 (ms) | Marked maximum (ms) | Marked ≥1 ms | Median change in whole p99 vs disabled (ms) |
| --- | ---: | ---: | ---: | ---: |
| Transactions | 0.113 | 8.960 | 2 | +0.316 |
| Stake | 0.038 | 0.323 | 0 | −0.395 |
| Both | 0.133 | 3.231 | 1 | +0.268 |

All three marked intervals of at least 1 ms overlapped collection. For the combined case the longest marked interval included 3.179 ms of collection. All 3,120 active root lookups hit the cache. Each block prepared a further 16 pools. These short chains never finished the successor root or crossed an epoch. Tracing can change when the runtime evaluates and collects objects. The timers do not capture every indirect cost.

#### Reward completion

Forced completion occurred at the first late block in all eleven layouts that crossed the deadline in each diagnostic mode. It ranked among the two slowest validations in every such run. In the separate test, moving just the last block from slot 5,656 to 5,657 triggered completion in all twelve comparisons. The median increase for that block was **37.504 ms disabled and 36.456 ms enabled**. This explains a large source of latency common to both builds. It cannot explain the four live misses on chains that never crossed the deadline.

#### Limits and next test

The [Linux guest](readiness/relay/host.json) reported an AMD Ryzen 9 5950X and about 24 GiB RAM. All builds shared the same toolchain. The primary plans matched across 678 components apart from the added library. Guest swap was off and recorded CPU steal was below 0.001% across timed runs. Physical CPU isolation was unverified. The Vast.ai rental lasted about 36 minutes and cost **US$0.103** including storage. Running the benchmark after building took about eight minutes.

The clearest optimization target is the extra allocation. Measure allocations per transaction and per preparation step on the same inputs, then compare a lower-allocation build with the current one and identical controls. Preserve all collection pauses. Test the result over longer live chains with concurrent block arrivals, realistic UTxOs and scripts, epoch boundaries and independent hosts. This sequential replay cannot establish the production latency bound.

### Reproduce the relay comparison

Use the [integrated Linux toolchain](#reproduce-the-integrated-pilot), two distinct guest cores and no guest swap. The archived inputs require no running node or Cardano CLI. It reconstructs each signed block from the public headers, genesis configurations and [payments](readiness/primed/live/payments.cbor.gz). The driver verifies the schedule digest before replay. Start in the repository root with unused work and output paths.

```bash
base="$PWD/.work/relay-bench"
for profile in upstream-relay primed-relay trace-relay
do
  bash devnet/build.sh "$base/$profile" "$profile"
done
python3 readiness/relay_replay.py \
  "$base"/{upstream,primed,trace}-relay/relay-meter \
  "$base"/{upstream,primed,trace}-relay/dist-newstyle/cache/plan.json \
  "$base/work" "$base/results" --archive results/readiness/relay
python3 readiness/relay_report.py "$base/results" --export
```

To generate new private chains as in the original run replace `--archive results/readiness/relay` with `--cli "$(command -v cardano-cli)"`. Keep the disposable keys in the work directory private. The results contain the public genesis files, signed headers, schedules identified by digest, event timestamps, allocation counters and merged GC intervals. Use `--cpus A B` to change the default CPU IDs 0 and 1. The binary uses `+RTS -N2 -M512m -T -s -l-agu`. The [report checker](../readiness/relay_report.py) reconstructs the inputs and p99 results. It checks the header fields and roots. The Haskell node libraries check signatures during replay.

## Reducing allocation during validation

### Matched allocation design

The [matched relay experiment](#matched-relay-results) found an additional 52.3 kB of allocation per block on the validation thread. Test whether removing intermediate hash conversions, folding the pool map directly and deriving transaction index ranges without retaining a list of keys reduces this cost. Keep the commitment encoding and the 16-pool preparation budget fixed.

Compare the [primed implementation](../review/implementation.md#preparing-active-stake-before-forging) with the revised implementation on the same signed inputs. For each build subtract the total validation-thread bytes with commitments disabled from the total with them enabled. Compare these differences within each of four passes per layout. Report the median reduction, its range and any regressions. Count all validation intervals including first blocks and garbage collection. Measure whole-process allocation, peak RSS and validation p99 separately. Use the same push-to-valid interval as the matched relay experiment. This is a local allocation study. Timing and memory are descriptive only.

Run all 24 layouts in four balanced orders per layout. Each of the four build and network combinations occupies each position once. Also replay the [signed fork schedule](#replaying-fixed-arrivals-on-linux) in four balanced orders. Check expected adoptions and branch switches. Use the earlier marked schedule to distinguish empty sibling blocks with and without stake preparation. Group the 24 straight chains by transaction count to assess how allocation changes with block size.

The design reuses inputs examined during development. Three straight layouts and the fork schedule were used to check an intermediate implementation. There is no independent holdout. Record system swap activity and retain every run. A reduction in bytes allocated during validation does not establish a reduction in peak memory or relay latency.

### Relay allocation results

**Extra validation allocation fell from 52.3 to 32.8 kB per block.** The final revision reduced it in all 96 straight-chain comparisons and all four fork comparisons. The [retained measurements](readiness/allocation/summary.json) use decimal kB and MB. Each entry compares the increase from enabling commitments in the [primed build](../review/implementation.md#preparing-active-stake-before-forging) with the increase in a [revised build](../review/implementation.md#reducing-allocation-during-validation). The percentage is the median of the paired reductions.

| Revised build and input | Pairs | Primed median (MB) | Revised median (MB) | Median reduction | Range |
| --- | ---: | ---: | ---: | ---: | ---: |
| Index ranges, straight | 96 | 6.802 | 4.275 | 37.12% | 35.46–37.31% |
| Single-transaction fix, straight | 96 | 6.802 | 4.267 | 37.26% | 35.60–37.49% |
| Index ranges, forks | 4 | 35.435 | 23.744 | 33.03% | 32.93–33.19% |
| Single-transaction fix, forks | 4 | 35.448 | 23.704 | 33.18% | 33.02–33.45% |

Each comparison ran 400 processes on a 16 GB arm64 Mac with GHC 9.6.7 and two runtime capabilities. All 66,336 validation intervals per comparison were retained. The straight chains each included 1,579 payments in 130 blocks. Each fork run submitted 1,156 arrivals and measured 1,026 intervals including 130 two-block switches. All selected tips matched the schedule. Both revisions use the same consensus changes. The second comparison includes a library fix prompted by the mainnet measurements below. It reuses the same inputs.

On straight chains the median increase in validation-thread allocation fell from 2.32% to 1.49% in the final comparison. The extra bytes allocated by the entire process fell by a median of 34.0%. Both metrics measure cumulative allocation. The memory target concerns peak resident memory.

#### Where the savings occurred

For each block take the median extra bytes across four passes. The table gives the median of those values in each group for the final comparison. The sibling labels infer preparation from agreement between six earlier instrumented runs on the same signed schedule.

| Block group | Blocks | Primed (bytes) | Final (bytes) |
| --- | ---: | ---: | ---: |
| Empty | 617 | 26,344 | 18,604 |
| One transaction | 280 | 28,380 | 19,720 |
| 2–9 transactions | 1,424 | 35,692 | 25,136 |
| 10–99 transactions | 745 | 58,972 | 38,768 |
| At least 100 transactions | 54 | 420,874 | 229,020 |
| Empty sibling during preparation | 72 | 26,252 | 18,532 |
| Empty sibling after preparation | 58 | 2,710 | 2,360 |

One sibling after preparation had a higher median. The 130-block straight chains end before preparation can finish. They overrepresent the cost of preparing the next stake distribution relative to a full epoch. The savings on large blocks and on empty siblings during preparation suggest both changes matter. This experiment does not isolate their individual effects.

#### Mainnet root computation

The [standalone driver](../scripts/Allocation.hs) measured GHC thread allocation on decoded inputs from epochs 640–669. It forced each input list before measuring, computed one stake root per epoch and computed transaction and combined roots for each block. Measurements include the driver work inside those calls. They exclude file I/O, block decoding, ledger validation and network traffic. This reuses the published pool rows and cannot independently establish the ledger distribution.

Both revisions matched the reference transaction roots for all 638,103 blocks containing 5,570,192 transaction IDs. The [runner](../readiness/allocation_mainnet.py) checked the Python stake roots, compared every combined root with the primed library and matched the [published sequence hashes](readiness/0-on.csv). A second build using the commands below reproduced both sets of counters across all 30 epochs.

| Cumulative allocation | Primed (MB) | Final (MB) | Reduction |
| --- | ---: | ---: | ---: |
| Transaction roots | 7,841.1 | 4,695.9 | 40.11% |
| Stake roots | 108.1 | 78.2 | 27.68% |
| Combined roots | 1,046.0 | 882.7 | 15.62% |
| Total | 8,995.2 | 5,656.7 | 37.11% |

The first revision saved 36.37% overall but increased transaction-root allocation from 92.3 to 96.9 MB across 83,029 single-transaction blocks. Reusing the encoded prefix for index zero brought that figure down to 29.9 MB. Transaction-root allocation exceeded the reference in 23 individual blocks after the fix. Overall savings ranged from 29.39% to 47.89% by epoch.

#### Timing and peak memory

**The allocation improvement did not establish a latency improvement.** These are enabled minus disabled results on the straight chains. The control is the same binary on a private network with commitments disabled. The study did not include a fresh upstream timing control.

| Comparison | Build | Median p99 change (ms) | At least 1 ms | Median peak RSS change | At least 2% |
| --- | --- | ---: | ---: | ---: | ---: |
| First | Primed | +0.186 | 28/96 | +0.64% | 2/96 |
| First | Index ranges | +0.177 | 20/96 | +0.04% | 0/96 |
| Second | Primed | +0.258 | 24/96 | +0.05% | 1/96 |
| Second | Final | +0.033 | 28/96 | +0.07% | 2/96 |

System swap counters advanced during 117 of 400 runs in the first comparison and 98 of 400 in the second. Even among the 58 final pairs with no observed swap activity, 16 missed the latency target. In 18 of the 28 misses the enabled p99 interval overlapped at least 1 ms of garbage collection. In eight it overlapped at least 1 ms more collection than the disabled p99 interval.

The largest increase was 89.501 ms in the first pass of layout `3-upstream`. The enabled p99 occurred at slot 4177 with no recorded collection overlap. System swap counters advanced during that process. The disabled p99 occurred at slot 2609. Neither observation identifies the cause. On forks the final build missed the validation target once and the memory target once in four pairs. Retest on longer chains with swap disabled, repeated upstream controls and live receivers before drawing conclusions about production latency.

### Reproduce the allocation comparison

With the [Python dependencies](#reproduce-the-replay), run `python3 scripts/check_review.py --evidence allocation`. This checks the signed input schedules, event ordering, chain changes, paired counters and published epoch summaries. The archive contains counter samples and digests. Recomputing roots requires the decoded inputs.

For a fresh run use the [native build prerequisites](#mainnet-fixtures-and-replay-commands). Set `data` to a directory with the `trace/640` through `trace/669` directories produced by [the archive decoder](#fresh-ledger-replay). To create them in a new directory run `python3 readiness/fixtures.py "$data"` then `python3 readiness/archive.py "$data"`. No full ledger replay is required. The private chains use the published signed blocks. The library build uses the existing package indexes after the relay build. For a standalone build on a fresh machine append `--update-index` after `--library`.

```bash
set -eu
base="$PWD/.work/allocation-study"
for name in primed ranges lean
do
  bash devnet/build.sh "$base/$name" "$name-relay"
  bash devnet/build.sh "$base/lib-$name" "$name-relay" --library
done
mkdir -p "$base/results"
for name in ranges lean
do
  out="$base/results/ranges"
  if [ "$name" = lean ]
  then
    out="$base/results/final"
  fi
  python3 readiness/allocation.py "$out" \
    "$base/primed/relay-meter" "$base/$name/relay-meter" \
    "$base/primed/dist-newstyle/cache/plan.json" "$base/$name/dist-newstyle/cache/plan.json"
  python3 readiness/allocation_mainnet.py "$out" --run "$data" \
    "$base/lib-primed/Allocation" "$base/lib-$name/Allocation"
done
python3 readiness/allocation_report.py "$base/results" --export
```

The [comparison driver](../readiness/allocation.py) requires matching package plans within a trial. The [report](../readiness/allocation_report.py) checks that both trials used the same control binary and mainnet input traces. In the retained files `lean` identifies the revised arm within each directory. It means `ranges-relay` in `ranges` and `lean-relay` in `final`.

## Swap-free Linux qualification

### Protocol before measurement

The question is whether the [lower allocation](#relay-allocation-results) translates into consistently small costs. Keep the [acceptance criteria](#acceptance-criteria) unchanged. Treat a single host as a pilot. An isolated guest CPU can still share a physical core with other tenants.

Use Linux with a dedicated cgroup v2 CPU partition. Reserve complete sibling groups and select two different cores. Keep the monitor outside that partition. Require no swap device, zero swap capacity, a zero cgroup swap limit and no paging. Record CPU topology, frequency policy when available, memory headroom, pressure, steal and throttling. Check before and after each run and sample throughout. Reject a trial for changed placement, paging, CPU throttling, a cgroup memory event, less than 4 GiB available, memory stalls or at least 0.1% stolen CPU time on the selected cores over the trial. Require at least 40 GiB available before the historical replay. Check that the monitor covers the entire measured interval without gaps over five seconds. Report scheduling pressure separately since the validator's own threads can contend. Preserve failures and do not replace individual slow runs.

For relay validation use the 24 signed private layouts in the following randomly drawn order of zero-based layout indices. Use the [four balanced orders](../readiness/relay_replay.py) for each layout. Compare the optimized build against upstream with the same measurement driver, an identical upstream repeat and the optimized binary with commitments disabled. Use fresh ChainDB processes. Include every push-to-valid interval. Calculate p99 separately in each process, then subtract. Report all 96 differences and use the 24 layout medians for exploratory bounds. All layouts reuse the same payments.

```text
23 5 18 0 11 17 2 10 9 15 12 13 4 19 16 14 8 20 21 7 6 1 22 3
```

For the 30-epoch replay use the original Consensus 4.1 snapshot decoder and unmodified upstream analyser (U), a matched analyser with the commitment calculation off (D) and the optimized calculation on (E). Each process starts from the same checkpoint. After 128-block warm-ups use all six permutations in the drawn order `DEU UDE UED EUD EDU DUE`. Compare E against U and D. Report D against U to expose the cost of recording samples. Time the common benchmark start-to-done interval, peak resident memory and the nearest-rank p99 of each block's ledger time plus any timed commitment hook. Check the ordered block inputs in every arm, all roots against the independent reference in E and matching pool rows in D and E.

Report the median, all threshold misses and exact one-sided 95% upper bounds for the median using the sign test. Six rounds give a conservative bound at the largest observation. Never count individual blocks as independent replicates. A partial trial cannot qualify. These workloads measure validation and offline replay. Live synchronization and forging still require separate comparisons.

### Check the Linux environment

Use a disposable Linux VM or a dedicated machine with at least two cores for measurement and a separate core for background work. Choose two logical CPUs on different cores using `lscpu -e=CPU,CORE,SOCKET`. The [launcher](../readiness/qualify.sh) reserves their sibling groups in an isolated cgroup v2 partition. It requires Bash 5.1+, `setpriv`, `taskset`, pressure counters, the CPU, cpuset and memory controllers enabled at the root and support for isolated partitions. It refuses active swap. Start with swap disabled. The launcher does not change the machine's swap configuration.

Run from a clean checkout as a regular user with permission to launch the partition setup through sudo. The setup requires administrative access to create and remove a CPU partition. It drops privileges before running the measurement and monitor. The [monitor](../readiness/qualification_host.py) samples once a second outside the reserved cores. Each process has additional observations at its boundaries. The probes use only the Python standard library.

```bash
set -eu
base="$PWD/.work/qualification"
mkdir -p "$base"
cpus=2,4
account=$(id -un)
for task in relay replay
do
  sudo bash readiness/qualify.sh "$account" "$cpus" "$base/probe-$task" /usr/bin/python3 probe "$task"
done
```

The [local smoke records](readiness/qualification/probes.cbor.gz) cover four attempts in a 6 GiB Linux guest. The first crossed the 4 GiB floor. The other three passed the short CPU probe. Both explicit historical probes refused the machine before replay. These exercises tested admission and cleanup only. Neither local CPU timing nor the earlier allocation study qualifies as performance evidence under this protocol.

### Reproduce the Linux comparisons

Use the [native prerequisites](#reproduce-the-pilot), GHC 9.6.7, Cabal 3.12.1.0 and Python 3.11. Use a fresh output directory for each attempt. The examples assume the native libraries are available system-wide or under `$HOME/native/lib`. Keep the package indexes, compiler and build flags fixed. Avoid compiling, decoding archives or uploading results while a measurement is running.

```bash
python3 -m venv "$base/env"
py="$base/env/bin/python3"
"$py" -m pip install -r requirements.txt
for name in upstream lean
do
  bash devnet/build.sh "$base/$name-relay" "$name-relay"
  bash scripts/build.sh "$base/$name-replay" "$name-replay"
done
data="$base/data"
"$py" readiness/fixtures.py "$data"
"$py" readiness/archive.py "$data" --keep-from 8844
sudo bash readiness/qualify.sh "$account" "$cpus" "$base/relay" "$py" relay \
  "$base/upstream-relay" "$base/lean-relay"
sudo bash readiness/qualify.sh "$account" "$cpus" "$base/replay" "$py" replay \
  "$base/upstream-replay" "$base/lean-replay" "$data" --deadline "${REPLAY_STOP_AT:?Set a Unix timestamp}"
```

Set `REPLAY_STOP_AT` before starting the replay. It limits the analyser processes. The operator must allow time for export and remove any rented machine. All 18 full passes and the four warm-ups run sequentially. The upstream process writes its normal ledger CSV. Only the adapter writes pool rows and per-block commitment samples. The replay interval uses the analyser's own start and finish messages in all arms. The [historical checker](../readiness/qualification_replay.py) rechecks slots, transaction counts, pool rows, epoch totals and roots during collection. The [report checker](../readiness/qualification.py) recomputes the paired statistics and environmental checks from compressed records. Keep the raw files for an independent root audit. Reprocess completed runs with the following commands.

```bash
"$py" readiness/qualification.py "$base/relay" report
"$py" readiness/qualification.py "$base/replay" report
```

### Swap-free relay results

The [384 processes](readiness/qualification/relay/summary.json) produced 49,920 validation intervals. Each process validated 130 signed blocks. Its p99 is the second slowest interval. For each of 24 layouts we took the median of four paired p99 differences. The bounds use the 17th smallest layout median, with 96.8% sign-test coverage under independence. The same host and payments recur across layouts. Treat these bounds as exploratory.

| Comparison | Median p99 change | Upper bound | Pairs ≥1 ms | Median peak RSS change | Upper bound | Pairs ≥2% |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Enabled vs upstream | +0.235 ms | +2.451 ms | 42/96 | +0.653% | +0.844% | 3/96 |
| Identical upstream repeat vs upstream | +0.179 ms | +1.541 ms | 38/96 | −0.048% | −0.031% | 0/96 |
| Disabled vs upstream | +0.002 ms | +0.857 ms | 39/96 | +0.552% | +0.568% | 1/96 |
| Enabled vs disabled | +0.817 ms | +1.787 ms | 39/96 | +0.108% | +0.338% | 1/96 |

**The relay missed the validation target even with swap disabled.** The identical upstream comparison also missed. In all 42 enabled misses the p99 block overlapped at least 1 ms of garbage collection. Only 22 had at least 1 ms more overlap than upstream. The p99 blocks occurred at different heights in 33 misses. Timing noise alone can move this statistic beyond the target. These results cannot attribute the difference to commitment computation or rule out an effect.

The median extra allocation on the validation thread was 4,350,364 bytes per layout against upstream, about 33.5 kB per block. The upper bound for median peak resident memory stayed below 2% on these small private inputs. A longer live test with an identical upstream repeat is still needed.

The guest reported an Intel Xeon W-2133 with five virtual CPUs. We reserved CPUs 2 and 4. The [monitor](readiness/qualification/relay/monitor.cbor.gz) covered all 384 runs with 628 observations, at least 47.9 GiB available, no guest swap or throttling and 3 stolen ticks out of 125,797. Physical CPU sharing and the host's own swap activity were unobservable. Recheck the retained timings with `python3 scripts/check_review.py --evidence linux-relay`.

### Historical replay interruption and retry

The first swap-free replay attempt stopped during the first upstream measurement. The [monitor](readiness/qualification/replay-attempt1/monitor.cbor.gz) recorded a 12.810 s gap after about 4 h 21 min. The limit is 5 s. Both instrumented passes finished and the enabled roots matched. The upstream CSV contained 439,021 complete lines of block data followed by a partial line. There is no complete three-way round. Exclude this attempt from performance estimates.

Guest I/O pressure was elevated immediately after the stop. The records do not establish why the monitor stalled. For a second attempt on the same guest, put the measurement output directory under `/dev/shm` for all three arms. This keeps the monitor journal and analyser output off the guest disk. Keep the ledger, block archive, binaries and checkpoint in their original locations. Repeat all warm-ups and all six permutations from the beginning. Apply the original monitoring and acceptance rules. The comparison measures replay with temporary measurement files in memory. It cannot establish the cost of writing those files to disk.

### Swap-free mainnet replay results

All six rounds finished. Each of the 18 full passes validated the same 638,103 blocks with 5,570,192 transactions across epochs 640 through 669. Each enabled pass matched the reference commitment sequence in every epoch. The Python and Haskell calculations share the ledger's active pool distribution. We checked the initial distribution against the snapshot and positive weights against the stake archive. This does not independently implement Cardano's stake selection rules.

**Against upstream, the median replay time increased by 0.498% and validation p99 increased by 0.311 ms.** All six p99 differences stayed below 1 ms. Two peak memory differences exceeded 2%. The replay comparison with the calculation disabled also missed the validation target twice. The evidence does not establish consistently low overhead.

Read the [paired differences and process counters](readiness/qualification/replay/summary.json) with the [protocol](#protocol-before-measurement). The table shows the median, one-sided upper bound and number of misses across six rounds. The bound is the maximum for these six observations, with nominal 98.4% sign-test coverage under independence. The rounds share a guest and inputs.

| Comparison | Replay time | Validation p99 | Peak resident memory |
| --- | ---: | ---: | ---: |
| Enabled vs upstream | +0.498%, +2.241%, 1/6 | +0.311 ms, +0.933 ms, 0/6 | −2.560%, +8.431%, 2/6 |
| Enabled vs disabled | +0.414%, +2.759%, 2/6 | +0.415 ms, +1.704 ms, 2/6 | +0.015%, +6.194%, 2/6 |
| Disabled vs upstream | +0.388%, +4.035%, 2/6 | −0.258 ms, +0.864 ms, 0/6 | +1.160%, +3.478%, 3/6 |

The 1% limit is a comparison point for offline replay. Only live network synchronization can establish the synchronization criterion. The replay uses a Consensus 4.1 adapter to read the historical checkpoint. The relay uses Consensus 5.5. They share a [commitment library](https://github.com/jtranq/cardano-ledger/commit/1ea0023867f39cb065daa8c77038aefff576539d). The replay adds the calculation to full ledger validation of historical blocks. Those blocks lack the proposed header field.

#### What the controls show

The disabled adapter still records samples and writes pool weights. Its replay time differed from upstream by as much as +4.035%. Its peak resident memory ranged from 14.21 to 15.72 GiB. Upstream ranged from 14.57 to 15.92 GiB and enabled from 14.63 to 15.94 GiB. The negative median memory difference against upstream is insufficient evidence of a memory saving. Total allocation increased by a median of 0.736% against upstream and 0.088% against the disabled adapter. Total allocation counts bytes over a process lifetime. Peak resident memory measures the largest resident footprint at any one time.

As a diagnostic we also timed the calculation alone. Across six enabled passes the [commitment code](https://github.com/jtranq/ouroboros-consensus/blob/8fcd4f7715ef88dd921a7947e12b74096c64152d/ouroboros-consensus-cardano/src/unstable-cardano-tools/Cardano/Tools/DBAnalyser/Commitments.hs#L201-L246) took 41.7 to 42.8 seconds per pass. Its p99 ranged from 0.383 to 0.400 ms. The longest individual observation was 88.933 ms. This interval includes pauses during the calculation and excludes sample writes. Subtracting the p99 of two validation runs answers a different question from taking the p99 of this interval.

#### Monitoring and reproduction

The [retry](readiness/qualification/replay) ran for 29 hours 13 minutes including warm-ups and audits. The monitor collected 104,820 observations with a maximum gap of 1.009 s. Available memory remained above 30.5 GiB. We recorded zero guest swap, zero memory pressure stalls in the partition, no throttling and 486 stolen ticks out of 21,037,074. These checks apply to the guest. We could not verify physical isolation.

Run `python3 scripts/check_review.py --evidence linux-replay` to recheck the plans, run order, monitor coverage, clocks, process counters and recorded root digests. The repository retains the per-block timing pairs and epoch digests. Recomputing roots from the blocks requires the [original inputs](#reproduce-the-linux-comparisons). To match the retry, replace the replay output path in the launcher with a fresh path under `/dev/shm`. Allow at least 3 GiB there for the records. Use the same output filesystem for every arm.

### Recovering partial stake preparation

**With 179 blocks of preparation the candidate reused 2,864 of 2,875 leaves.** The private producer signed 460 blocks in epoch zero. Slot 500 was empty. The first block of epoch one arrived at slot 501. We serialized the ledger state at five earlier points, decoded it, reattached the corresponding ledger tables and replayed the intervening signed blocks. At each step we checked the cached root against fresh derivation and the signed header through application and reapplication. After applying the crossing block we returned to the pre-boundary state and ticked it again. The separate cluster test covers an actual competing fork.

| Blocks replayed before crossing | Leaves left to hash | Fresh median (ms) | Candidate median (ms) | Candidate p99 (ms) |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 2,875 | 2.318 | 2.323 | 2.675 |
| 1 | 2,859 | 2.319 | 2.312 | 2.596 |
| 90 | 1,435 | 2.325 | 1.163 | 1.288 |
| 179 | 11 | 2.325 | 0.012 | 0.020 |
| 180 | 0 | 2.325 | 0.001 | 0.004 |

We timed the [root calculation](../devnet/lifecycle/Main.hs) on macOS arm64 with GHC 9.6.7. Each depth uses 200 alternating cold and candidate pairs after one warm-up. All pairs reuse the same boundary state and empty block. These timings exclude snapshot I/O, ledger ticking, transaction processing and networking. The fresh path folds the whole active map even when a prepared root exists. The local machine used swap. At 180 blocks, 59 measurements were below the clock resolution. These observations cannot qualify end-to-end latency.

The signer held half the stake to produce a dense chain. Other weights came from the [existing workload](readiness/weights.json). A first attempt started outside the ledger forecast horizon and produced no sample. Allowing 25 seconds for startup let the producer begin at genesis. The [retained chain](readiness/preparation/boundary.cbor.gz) includes public genesis files and 471 signed blocks. The [checker](../readiness/recovery_boundary.py) reconstructs both distributions from the unchanged genesis stake and checks all commitments. Haskell additionally applies the historical prefix and the first crossing block.

Run `python3 scripts/check_review.py --evidence preparation` to recheck the archive. To repeat the timings in a scratch directory after [building the candidate](../review/reproduction.md#test-the-full-candidate), run the following commands. Add `--smoke` for two rounds without writing measurements.

```bash
mkdir -p "$base/recovery"
cp results/readiness/preparation/boundary.cbor.gz "$base/recovery/"
python3 readiness/recovery_boundary.py "$base/recovery" --build "$base/resume"
python3 readiness/recovery_boundary.py "$base/fresh" --build "$base/resume" --generate "$cli"
```

### Investigating the memory misses

**The 8.431% increase is a paired peak RSS difference in round two.** All three processes validated exactly the same 638,103 historical blocks. The enabled adapter (E) peaked 1,269.4 MiB above upstream (U) and 745.8 MiB above the disabled adapter (D). D itself peaked 523.7 MiB above U. These are differences between separate high water marks. They cannot identify which objects occupied memory at the peak.

| Round | U MiB | D MiB | E MiB | E vs U | E vs D | D vs U | Change in GHC peak heap, E − U (MiB) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 15,707.9 | 16,096.7 | 15,103.4 | −3.848% | −6.171% | +2.475% | −602 |
| 2 | 15,056.7 | 15,580.4 | 16,326.2 | **+8.431%** | +4.786% | +3.478% | +1,379 |
| 3 | 14,915.7 | 15,377.8 | 15,497.1 | **+3.898%** | +0.776% | +3.098% | +686 |
| 4 | 15,891.7 | 15,867.0 | 14,977.7 | −5.752% | −5.605% | −0.156% | −987 |
| 5 | 15,242.8 | 15,161.9 | 15,048.8 | −1.273% | −0.746% | −0.531% | −179 |
| 6 | 16,305.2 | 14,549.1 | 15,450.3 | −5.243% | +6.194% | −10.770% | −1,037 |

The unchanged upstream executable varied by 9.316% from smallest to largest peak. The corresponding spreads were 10.637% for D and 9.003% for E. Within each arm, cumulative allocation varied by less than 0.001%. The largest E peak was 21 MiB above the largest U peak. Comparing those two maxima cannot replace the paired test. The two E vs U misses still count.

We recovered the [runtime counters](readiness/memory/original.json) from the original logs and matched them to all 18 published process records. The correlation between peak RSS and GHC peak heap size was 0.998 across these processes. [GHC 9.6.7](https://github.com/ghc/ghc/blob/ghc-9.6.7-release/rts/Stats.c#L528-L566) records peak memory obtained from the system separately from live bytes sampled at major collections. In round two, E reported 36 such samples and U reported 39. The original logs cannot tell us when RSS peaked or which objects remained live. Check this analysis with `python3 scripts/check_review.py --evidence original-memory`.

### Memory diagnostic design

Run four fresh processes over epochs 640–669 in order U, E, D, U. Keep the pinned historical analysers, nonmoving collector, 64 MiB nursery, one GHC capability and heap growth factor `-F2`. Use full ledger validation and the same signed blocks throughout. Retain both U observations so the result shows sensitivity to the baseline. Compare E with the first U and with D. Use the second U to measure repeatability. Check all ordered inputs and the per-epoch root sequence.

Collect [Linux process counters](https://docs.kernel.org/filesystems/proc.html) once per second from outside the isolated CPU partition. Record the latest complete CSV slot as a lower bound on replay progress. Buffers delay its visibility. Sample `LazyFree` in `smaps_rollup` every 15 seconds when available. Keep GNU time's peak RSS as the primary measure. Check the observed high water mark against it. Preserve per-second maxima of allocated megablocks and blocks from GHC events and all major collection live-byte observations. Runtime tracing and sampling can perturb the workload.

If the time budget permits both additional passes, run E then U with `-F1.5`. The [collector](https://github.com/ghc/ghc/blob/ghc-9.6.7-release/rts/sm/GC.c#L1941-L1956) uses this factor when resizing older generations. Test whether earlier collection reduces peak RSS and what it costs in replay time. Apply the change to both arms. No node defaults change. This diagnostic cannot establish the one-sided confidence bound required for the 2% memory target.

Record the first second with the largest sampled heap, the time of the largest live sample and the first Linux RSS observation within 1% of the process peak. A brief high water mark can go unobserved. Leave the last time unset in that case. Compare the lower growth pair with each other and each process with its own original setting. Keep both upstream baselines in these comparisons.

To repeat the experiment use the [Linux replay inputs and builds](#reproduce-the-linux-comparisons). Reserve time for four full replays in the first window and two in the second. Set each deadline to a Unix timestamp. Use new output directories on a memory filesystem. Keep both builds and the VM unchanged between windows.

```bash
sudo bash readiness/qualify.sh "$account" "$cpus" /dev/shm/rss "$py" memory \
  "$base/upstream-replay" "$base/lean-replay" "$data" --deadline "${REPLAY_STOP_AT:?}"
sudo bash readiness/qualify.sh "$account" "$cpus" /dev/shm/tune "$py" memory \
  "$base/upstream-replay" "$base/lean-replay" "$data" --deadline "${LOWER_STOP_AT:?}" --lower-only
"$py" readiness/replay_memory.py /dev/shm/rss --compare /dev/shm/tune
```

The comparison checks executable hashes, build plans, CPU placement, input order and pool inputs. Monitoring covers each window separately. To run all six processes under one monitor instead, append `--tuned` to the first command and skip the second. The launcher skips the extra pair when less than 2.4 times the longest observed process duration plus two minutes remains. Check a single directory by omitting `--compare` and its argument.

### Memory diagnostic results

**The fresh replay did not reproduce the 8.43% increase.** At `-F2`, enabling commitments changed peak RSS by −0.207% against the first upstream run and +0.503% against the repeat. The disabled adapter had the highest peak of the four, 4.036% above the first upstream run. In the same binary the enabled run allocated 0.088% more cumulatively and peaked 4.079% lower. These single observations cannot establish a saving or exclude a regression.

| Process in run order | Heap growth | Peak RSS (MiB) | GHC peak heap (MiB) | Major collections | Replay (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Upstream | 2 | 15,493.4 | 17,050 | 38 | 2,855.5 |
| Enabled | 2 | 15,461.3 | 17,099 | 38 | 2,896.0 |
| Disabled | 2 | 16,118.8 | 17,780 | 37 | 2,931.5 |
| Upstream repeat | 2 | 15,384.0 | 17,003 | 39 | 2,939.8 |
| Enabled | 1.5 | 12,896.4 | 14,230 | 87 | 3,047.2 |
| Upstream | 1.5 | 12,124.5 | 13,377 | 92 | 2,982.2 |

**Lowering the growth factor reduced absolute memory use but missed the relative target.** Against its own standard run, the enabled process used 16.59% less peak RSS and replay took 5.22% longer. Upstream's peak fell by 21.19–21.74% against its two baselines. At [the same lower setting](readiness/memory/lower/summary.json), the enabled process used **6.37% more peak RSS** and took **2.18% longer** than upstream. We keep the existing runtime settings. None of these comparisons establishes a production bound.

At the standard setting, replay time with commitments rose 1.42% against the first upstream run and fell 1.49% against the repeat. The two upstream times differed by 2.95%. Both enabled runs reproduced all 638,103 reference roots. These are offline ledger replays with the historical adapter. The original memory misses still count.

Run `python3 scripts/check_review.py --evidence memory-trace` to recheck all six processes. The standard and lower settings ran in separate windows on one Vast.ai VM reporting an AMD Ryzen 9 7950X. In 11,725 and 6,095 host observations respectively, we recorded no guest swap, CPU throttling or memory pressure stalls in the partition. At least 29.4 GiB remained available. Guest isolation cannot guarantee exclusive use of the physical host.

Setup, six replays and export took about 5 hours 22 minutes. We estimate **US$3.19** before tax at US$0.59333 per hour including disk and US$0.00078125 per GB for 5.28 GB of guest traffic. We verified the exports before deleting the VM.

#### Where memory rose

In all four [standard traces](readiness/memory/standard/summary.json), RSS first reached 99% of its eventual peak during reported progress through epoch 659. The largest late jump appeared around slot `199633000` even in both upstream processes. The largest live sample preceded the largest heap sample by several minutes in all four runs. The later RSS high water mark alone cannot identify live objects.

We selected three adjacent 3,000-slot windows after inspecting these traces. The middle window covers slots `199632000` through `199634999`. We extracted the same rows from all 18 original replay logs and checked their ledger timings against the published per-block clocks.

| Window | Blocks | Transactions | Spending inputs | Redeemers | Original runs, allocation during ledger operations (GiB) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Before | 134 | 855 | 1,944 | 533 | 1.01–1.26 |
| Middle | 153 | 1,418 | 13,211 | 11,270 | 10.24–10.81 |
| After | 146 | 1,735 | 4,127 | 1,425 | 2.22–2.47 |

In round two the middle window accounted for 10.43 GiB of cumulative allocation with commitments enabled and 10.56 GiB upstream. These counters cover ledger operations and exclude the separate commitment hook. The allocation burst appeared in all three configurations. The data cannot attribute the original difference to a specific transaction, the collector or the commitment code. The original runs lack RSS timestamps. With lower heap growth the enabled process reached 99% of peak RSS as early as epoch 644. Upstream at that setting first did so in epoch 659.

Run `python3 scripts/check_review.py --evidence memory-burst` to verify the [retained rows](readiness/memory/burst.cbor.gz) against ledger clocks and the archived slot and transaction count digest. To recount inputs and redeemers from the actual blocks, run `python3 readiness/replay_burst.py results/readiness/memory --immutable "$data/full/db/immutable"`. The archived counts alone do not verify those fields. To regenerate the slices add `--extract` with a directory containing the original and diagnostic analyser CSVs named after each process.

### Cost of both Linux trials

One Vast.ai VM cost an estimated **US$3.40** for both trials, including setup, the interrupted attempt, the full retry and export. At the quoted rates, 36.47 hours at US$0.09259 per hour including disk cost about US$3.38. The guest recorded 6.88 GB of traffic in both directions combined at US$0.00390625 per GB. The total uses unrounded rates and excludes tax. This is a rental estimate for research. It does not predict operator costs or guarantee the same rental price.

The four builds used GHC 9.6.7 and Cabal 3.12.1.0. Setup required refreshing the package index. The relay trial took about 11 minutes after compilation. The interrupted replay took about 4 h 21 min and the complete replay took about 29 h 13 min. Export resumed after connection drops. We verified the transferred files against SHA-256 checksums before deleting the VM. A second run of the checker on a separate machine reproduced the published clocks and epoch summaries from raw output and locally retained mainnet inputs. This covered all 18 full passes and both complete passes from the rejected attempt.

## Upstream relay repeatability

### Protocol before timing

On the [130-block fixture](#swap-free-relay-results) the p99 was the second slowest block in each process. Even identical upstream binaries differed by at least +1 ms in 38 of 96 pairs. Before testing another optimization, measure the variation between two executions of the same upstream binary on a longer chain.

Use the `upstream-relay` build with the existing ChainDB measurement driver. Generate a single signed private Conway chain of 10,256 blocks at consecutive slots. Repeat the [8,192-row demand profile](readiness/long-sync/traffic.csv) from its beginning to fill the chain. Generate fresh payments throughout. Hold the exact chain bytes and executable fixed. Use the [Linux host checks](#protocol-before-measurement) and record whether the host is virtualized. A VM pilot cannot establish physical isolation.

Run eight consecutive pairs with fresh databases and processes. Exclude the first 256 validations in **each** process from steady-state latency and validation-thread allocation. Report full-chain p99 too. Retain the whole process for peak RSS, CPU pressure and total allocation. Measure ledger push to valid candidate including any overlapping garbage collection. Record each run's nearest-rank p99, second minus first and absolute difference. Compare peak RSS in both directions using the larger value divided by the smaller. The main repeatability check requires the one-sided 95% upper bounds for median absolute p99 difference and median symmetric peak RSS difference to fall strictly below 1 ms and 2% respectively. Report every individual miss, including negative latency differences with magnitude at least 1 ms. A median bound cannot guarantee every run meets a limit.

For scale sensitivity compare the same processes over the first 130, 1,000, 5,000 and 10,000 validations after warm-up. These nested windows are diagnostics. The eight process pairs are the units of analysis. The seventh order statistic gives 96.48% sign-test coverage if pairs are independent. All pairs share one host and input. Report per-process garbage collection overlap, allocation counters and Linux scheduling pressure without subtracting them. Retain failed attempts and exclude incomplete trials. This exercise calibrates the measurement and cannot satisfy any additional mainnet acceptance criterion.

### Reproduce the repeatability test

Use the [Linux setup and environment probe](#check-the-linux-environment) for `relay`. The launcher also needs `systemd-detect-virt` and GNU `/usr/bin/time` for this test. Reserve at least 2 GiB in `/dev/shm` for the temporary chain, fresh databases, event logs and measurements. Install the [native dependencies](#reproduce-the-pilot), GHC 9.6.7, Cabal 3.12.1.0 and Python 3.11. From the repository root run the following commands after a successful probe.

```bash
set -eu
base="$PWD/.work/qualification"
python3 -m venv "$base/env"
py="$base/env/bin/python3"
"$py" -m pip install -r requirements.txt
bash devnet/build.sh "$base/upstream-relay" upstream-relay
fixture="$PWD/results/readiness/qualification/calibration"
"$py" readiness/relay_fixture.py "$fixture"
work=$(mktemp -d /dev/shm/calibration.XXXXXXXX)
sudo bash readiness/qualify.sh "$(id -un)" "$cpus" "$work/output" "$py" \
  calibration "$base/upstream-relay" "$fixture"
"$py" readiness/qualification.py "$work/output" report
cp -R "$work/output" "$base/calibration-$(basename "$work")"
```

The [signed chain](readiness/qualification/calibration/chain.cbor.gz) contains the public genesis configuration, signed headers and payments. The fixture checker rebuilds the body components and verifies the header links and body hashes. The relay validates the signed blocks. The harness checks the binary and chain digests before every run and again after the last run. Use the archived chain for exact comparisons.

To create an independent fixture with fresh signing keys, use `cardano-cli` 11.7.0.0 and the same measurement driver. The [generator](../readiness/relay_fixture.py) creates keys in a temporary directory. This is a new chain with the same demand.

```bash
"$py" readiness/relay_fixture.py "$base/fresh" --generate \
  "$(command -v cardano-cli)" "$base/upstream-relay/relay-meter"
```

### Peak memory correction before repeating the trial

All 16 processes in the first trial reported exactly 253,820,928 bytes of peak RSS. We investigated before interpreting the result. On the same guest we launched `/usr/bin/time -f %M /usr/bin/true` from Python with the same working directory option as the relay launcher. Python's outer `wait4` returned 33,992 KiB before restoring the chain and 243,656 KiB after restoration. GNU time reported 1,152 KiB for the child both times. The outer counter can include memory from the launcher before it executes the new program.

Keep all first-trial traces and latency differences. Discard the outer counter as evidence of relay RSS. Repeat all eight pairs on this VM with GNU time between Python and the relay. Retain both readings for comparison. Use only the inner child's peak RSS for the memory bound. Keep the same executable, chain, resource controls, warm-up, process order, estimators and thresholds. Report both trials separately, including any disagreement. This changes the measurement of process memory. The latency clock remains inside ChainDB.

### Repeatability results

**The 10,000-block control did not reliably resolve a 1 ms difference.** The first series met the latency bound. The second exceeded it with the same upstream executable and signed inputs. Neither series enabled commitments. These measurements describe the variation between repeated runs. They cannot assign a cost to the proposal.

Each series ran 16 fresh processes in eight pairs. Each process validated all 10,256 blocks with 89,988 synthetic payments and 2,875 registered pools. We measured 88,208 payments over 10,000 blocks after warm-up. All slots fell in one private epoch. The input uses mainnet demand counts with synthetic payment bodies. It omits Plutus, a mainnet-sized UTxO set and network delivery.

The table reports the median absolute p99 difference, its one-sided upper bound and the number of pairs with absolute difference at least 1 ms. Each row uses the same processes. The p99 moved from the second slowest validation at 130 blocks to the 101st slowest at 10,000.

| Validations per process | First median | First bound | Misses | Repeat median | Repeat bound | Misses |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 130 | 2.444 ms | 2.578 ms | 6/8 | 0.817 ms | 2.019 ms | 3/8 |
| 1,000 | 1.158 ms | 1.400 ms | 5/8 | 0.897 ms | 1.766 ms | 3/8 |
| 5,000 | 0.950 ms | 1.193 ms | 4/8 | 0.521 ms | 1.158 ms | 2/8 |
| 10,000 | 0.506 ms | 0.646 ms | 0/8 | 0.889 ms | 1.077 ms | 2/8 |
| All 10,256 | 0.416 ms | 0.673 ms | 0/8 | 0.653 ms | 1.043 ms | 2/8 |

The two misses in the repeat were −1.462 ms and −1.077 ms. In each case the second run was faster. A one-direction comparison would have missed both. The 10,000-block bound was smaller than the 130-block bound in both series. Increasing the window alone did not establish a stable baseline.

The [first report](readiness/qualification/calibration-first/summary.json) excludes the contaminated RSS values and leaves the joint outcome unset. The [probe](readiness/qualification/calibration-first/rss-probe.json) records the launcher effect. In the [repeat](readiness/qualification/calibration/summary.json) the outer reading was again constant at 241.37 MiB. The inner measurement ranged from 227.74 to 230.00 MiB. The median symmetric difference was 0.242%, the upper bound was 0.564% and the largest difference was 0.895%. No pair reached 2%. This result establishes memory repeatability for this control on this guest. It does not measure the candidate's memory overhead.

#### Runtime observations and limits

In the repeat, garbage collection overlapped 1,326 of the 1,600 slowest validations when taking the slowest 100 per process. The validation thread allocated about 1.573 MB per measured block. Linux reported 30.7 to 34.4 seconds of CPU pressure per process window and 55,464 to 61,700 involuntary context switches per invocation. CPU pressure measures time when at least one task in the partition was waiting for CPU. It can include contention between the validator's own threads. The process window includes trace extraction. These observations cannot establish what caused either miss.

Both series ran sequentially on one KVM guest reporting a Core i7-7700. We used guest CPUs 2 and 4, two GHC capabilities and the same 512 MiB heap cap. The monitor recorded 764 and 770 observations. Both series passed all guest checks with swap disabled, no throttling, no memory stalls and six stolen ticks in each series. We could not verify exclusive physical CPU use or host swap. Before using this workload for a candidate decision, repeat the controls on dedicated swap-free hardware.

The VM cost approximately **US$0.11** including setup, both series and export. We used about 1.16 hours at US$0.0875 per hour including disk and recorded 1.86 GB of combined traffic. The early package index refresh and a missing Python import were corrected before collection. We rechecked the exported checksums and recomputed the paired percentiles locally. Run `python3 scripts/check_review.py --evidence calibration-first` and `python3 scripts/check_review.py --evidence calibration` to reprocess both series.

## Optimized relay comparison

### Comparison protocol before timing

The [long controls](#repeatability-results) measured how much identical relays varied. This experiment asks how much the optimized implementation adds to ChainDB validation on the same payment workload. It is a private, single-epoch replay. It does not measure propagation, synchronization, forging or epoch transitions.

Use the [archived payments](readiness/qualification/calibration/chain.cbor.gz) to sign two fresh chains at slots 0 through 10,255. Both contain the same 89,988 transfers. They share Shelley stake and funds. The network magic selects the header format. The private Byron keys, signatures and parent hashes can differ. Verify the genesis files, body bytes, header links, 34-byte increase and commitments against the Python implementation. Restore both chains from public files only. Check the input digest before and after each process.

Run eight consecutive rounds. Each uses four fresh processes with separate databases. The upstream and repeat labels use the identical upstream binary and legacy chain. The disabled and enabled labels use one optimized binary. Only the enabled process sees the new headers. Use the two sets of four orders in [the runner](../readiness/relay_comparison.py). Each label appears twice in each position and each ordered pair of adjacent labels occurs twice within rounds.

- **Primary comparison.** Subtract upstream p99 from enabled p99 in each round. Time ledger push through valid candidate, including overlapping garbage collection. Discard the first 256 validations from each latency sample. Take the nearest-rank p99 of the remaining 10,000 (88,208 transfers). Also report full-run p99. Measure peak RSS over the entire relay child with GNU time. Express its increase as a percentage of upstream RSS.
- **Other comparisons.** Report enabled against disabled, disabled against upstream and the repeated upstream against upstream with the same signs and denominators. Also apply the [absolute repeatability test](#protocol-before-timing) to the two upstream processes in each round. Never deduct control variation from candidate results.
- **Interpretation.** Report all eight differences, the median, the one-sided sign bound and the number reaching or exceeding +1 ms or +2%. The seventh smallest difference has 96.48% coverage for the median under independent rounds. A bound below the target does not establish that every run meets it. The rounds share one host and workload. Retain GC overlap, allocation, CPU pressure and context switches for diagnosis. Apply the [Linux environment checks](#check-the-linux-environment) throughout. A VM cannot establish physical isolation.

### Reproduce the optimized relay comparison

Follow the [repeatability setup](#reproduce-the-repeatability-test) through the upstream build and Linux probe. Keep the same `base`, `py` and `cpus` variables. Reserve 3 GiB in `/dev/shm`. Run from the repository root.

```bash
set -eu
bash devnet/build.sh "$base/lean-relay" lean-relay
fixture="$PWD/results/readiness/qualification/comparison"
"$py" readiness/relay_pair.py "$fixture"
work=$(mktemp -d /dev/shm/comparison.XXXXXXXX)
sudo bash readiness/qualify.sh "$(id -un)" "$cpus" "$work/output" "$py" \
  comparison "$base/upstream-relay" "$base/lean-relay" "$fixture"
"$py" readiness/qualification.py "$work/output" report
cp -R "$work/output" "$base/comparison-$(basename "$work")"
```

To sign new chains with disposable keys replace the fixture path with a new directory name and run `"$py" readiness/relay_pair.py "$fixture" --generate "$cli" "$base/lean-relay/relay-meter"` with `cli` pointing to Cardano CLI 11.7.0.0. This changes the signed headers. Reproduction with the archived pair needs no keys or CLI.

### Optimized relay results

**Peak memory stayed within 2% in all eight rounds. Added validation p99 exceeded 1 ms in three.** The median increase against upstream was 0.520 ms. The upper bound on the median was 2.203 ms. This bound describes uncertainty about the median of eight differences. The largest observed increase was 3.021 ms.

We fixed the [chains and protocol](https://github.com/jtranq/cardano-consensus-commitments/tree/4ad8197) before collecting timings. All 32 processes completed on one KVM guest. Each row below compares run-level p99s on the same 10,000 blocks after warm-up. The controls reused exactly the same signed input. The enabled chain added 34 bytes per header. RSS includes warm-up. A miss means the signed increase reached or exceeded the limit.

| Comparison | Median p99 change | Upper bound | Misses (1 ms) | Median RSS change | Upper bound | Misses (2%) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Enabled vs upstream | +0.520 ms | +2.203 ms | 3/8 | +0.434% | +0.843% | 0/8 |
| Enabled vs disabled | +0.312 ms | +0.945 ms | 1/8 | +0.387% | +0.848% | 0/8 |
| Disabled vs upstream | +0.680 ms | +1.482 ms | 3/8 | +0.205% | +0.394% | 0/8 |
| Repeat vs upstream | +0.176 ms | +0.796 ms | 1/8 | +0.019% | +0.437% | 0/8 |

The comparison within the optimized binary had a smaller upper bound of 0.945 ms. One round reached 1.078 ms. Including the first 256 blocks raised that bound to 1.036 ms. Against upstream the full-chain bound was 2.167 ms. The disabled binary also exceeded 1 ms against upstream in three rounds.

| Round | Enabled minus upstream p99 | Enabled minus disabled p99 | Repeat minus upstream p99 | Enabled vs upstream peak RSS |
| ---: | ---: | ---: | ---: | ---: |
| 1 | +3.021 ms | +0.945 ms | +4.013 ms | +0.010% |
| 2 | +0.803 ms | -0.679 ms | +0.716 ms | -0.143% |
| 3 | +2.203 ms | +1.078 ms | +0.066 ms | +0.843% |
| 4 | +0.236 ms | -0.367 ms | +0.796 ms | +0.835% |
| 5 | -2.847 ms | +0.198 ms | -3.590 ms | +1.245% |
| 6 | +1.089 ms | +0.333 ms | +0.285 ms | +0.454% |
| 7 | -1.430 ms | +0.513 ms | -0.701 ms | +0.415% |
| 8 | +0.061 ms | +0.291 ms | -0.223 ms | +0.334% |

Two upstream repeats differed by at least 1 ms in absolute value. Round 1 had both the largest apparent slowdown and a still larger slowdown between identical controls. In round 5 both differences changed sign. The median absolute control difference was 0.708 ms with a 3.590 ms upper bound. Symmetric peak RSS differences stayed below 0.472%. These controls show that timing varied substantially even without a code change. They cannot tell us how much of any individual difference came from the implementation.

#### Allocation and scheduling observations

Across the eight runs per configuration, GC overlapped 647 of the enabled relay's 800 slowest validations and 646 of upstream's 800. We took the slowest 100 in each run. GC overlapped the block at the p99 rank in four enabled runs and seven upstream runs. The validation thread allocated a median 1.587 MB per measured block with commitments and 1.573 MB upstream. The paired allocation increase ranged from 0.830% to 0.838%. Median CPU pressure was 49.19 seconds per enabled invocation and 49.40 seconds upstream. Median involuntary context switches were 63,622 and 64,639 respectively. These process windows include trace extraction. The observations do not identify a cause for the timing variation.

The guest reported a Xeon E5-2673 v4. The relay used CPUs 2 and 4, two GHC capabilities and a 512 MiB heap cap. The 2,598 monitor samples recorded 14 stolen ticks out of 521,088, no swap activity, no throttling and no memory pressure stalls. Physical CPU sharing and host swap were outside the monitor's view. No trial was discarded. The VM cost an estimated **US$0.13** for 1.68 hours at US$0.07292 per hour including disk and about 1.90 GB of traffic at US$0.00391 per GB.

Recompute the [report](readiness/qualification/comparison/summary.json) from the [signed inputs, event records and host samples](readiness/qualification/comparison) with `python3 scripts/check_review.py --evidence comparison`. Before interpreting a sub-millisecond change as reliable, repeat this design on dedicated swap-free hardware. This workload has no live peers, mainnet-scale UTxO set, script execution or epoch boundary. The [production criteria](#acceptance-criteria) remain unchanged.

## Combined node and Plutus recovery

**One optimized node passed the private network and recovery checks at 250,000 initial UTxOs.** We used the same [full node build](../review/implementation.md#combined-private-node) for the producer and both relays, the rejection tests and both branches of the fork. This was a functional trial on a 16 GB Apple silicon machine using swap. The nodes shared the host. No rental was required. We excluded these timings from the performance evidence.

### Combined node results

| Test | What happened |
| --- | --- |
| Live network | All three nodes agreed on the same 1,026 blocks across four private epochs. The checker reproduced every commitment from the transaction bytes and active pool weights. |
| Script execution | The producer accepted 8,919 transactions including 2,230 Plutus V2 spends. It rejected a signed spend with an incorrect redeemer during submission. |
| Stake rotation | The first epoch included 262 transfers of 100 ADA to a delegated account. Active stake increased by 26,200 ADA in epoch two. |
| Relay outage | We stopped the distant relay at block 828. The producer reached 894 before the restart. The relay replayed a snapshot, caught up to block 1,025 and matched the producer's tip and active stake. |
| Invalid headers | In two separate starts at the same UTxO count, the validator rejected a missing commitment and a validly signed block with the wrong commitment at height zero. It adopted neither branch. |
| Competing forks | Each branch included 222 transactions and 56 Plutus spends. Only the losing branch moved 2,700 ADA into delegated stake. After two epoch transitions the short node rolled back 68 blocks, adopted the winning tip and recovered the correct stake root. Both survived a restart. |
| Earlier fixtures rerun | The same executable also passed the small [rejection, snapshot and 16-block rollback tests](readiness/candidate/scenarios.json) and [three stake-changing forks](readiness/candidate/divergence.json) with rollback depths of 68, 57 and 58 blocks. |

The live workload used 2,875 pool weights and all 1,024 [mainnet demand samples](readiness/traffic.csv). The samples determine transaction counts and approximate byte sizes. They do not determine block packing. Both 100 Mbps links used simulated round trips of 90.84 and 209.39 ms. The private network used 10 ms slots and accelerated epochs. We queried three dormant outputs on each node and checked the block sequence stored by each after shutdown. The fork used three pools and its own accelerated clock.

The [script](../readiness/sum.uplc) checks that the redeemer equals the sum of 1 through 256. One transaction in four spends the preceding script output with an inline datum. The first development probe exhausted its declared 330 million steps even on the correct answer. We raised the declaration to 650 million steps and one million memory units for the trial. These are limits. The script represents a single synthetic computation. Transactions depend on the previous change output and most genesis outputs remain dormant.

The [published records](readiness/candidate) include the public genesis inputs, transaction witnesses, headers, node observations and a [summary](readiness/candidate/summary.json). The offline checker verifies payment signatures, dependencies, collateral, script witnesses and integrity hashes. It recomputes body hashes, stake roots and header commitments. The nodes executed the scripts and validated block signatures. The archived checks do not independently rerun Plutus, verify KES or derive the initial stake distribution from ledger state.

We also generated and counted [four larger genesis files](readiness/candidate/full-genesis.json) with 10,734,520 outputs each, matching the count in the [earlier mainnet sample](#what-was-checked). That count requires additional funds in the three-pool fixture. The large templates use a 45 billion ADA supply. **Only the smaller files were loaded into running nodes in this initial experiment.** See the [subsequent three-host trial](#three-host-results) for results at the larger count. The larger files test the input generator. Production-scale recovery, multiple physical hosts, diverse script execution and the four performance bounds remain open.

### Reproduce the combined node trial

Run `python3 scripts/check_review.py --evidence candidate` with the [Python dependencies](../requirements.txt) to check the archived records. To regenerate the large inputs and compare their sizes and hashes, run `python3 readiness/candidate_report.py results/readiness/candidate --full-genesis`. Allow at least 1 GB of temporary space. Each file is generated and checked in turn.

For a fresh run install the [native dependencies](#reproduce-the-pilot). Set `cli` and `stock` to the Cardano CLI 11.7.0.0 and unmodified cardano-node 11.2.4 executables. The local build used source archives from the pinned revisions, GHC 9.6.7 and Cabal 3.12.1.0. The archived binary's version string inherited the enclosing research checkout revision. Use the manifest pins for source identity and the [recorded hashes](readiness/candidate/faults/faults.json) for binary identity. Live runs generate disposable keys and new leader schedules, so block counts and hashes will vary.

```bash
set -eu
base="$PWD/.work/review-build/lean"
bash devnet/build.sh "$base" lean --negative
out=$(mktemp -d)
node="$base/honest"
bad="$base/incompatible"
python3 readiness/candidate_network.py "$node" "$cli" "$out/live" \
  --outputs 250000 --heap-mib 1800
python3 readiness/candidate_faults.py "$node" "$cli" "$stock" "$bad" "$out/faults" \
  --outputs 250000 --heap-mib 1800
python3 readiness/candidate_report.py "$out" --export
python3 devnet/scenarios.py "$node" "$cli" "$stock" "$bad" "$out"
python3 readiness/divergence.py "$node" "$cli" "$out" --rounds 3
```

The [generator](../readiness/script_workload.py) contains the compiled script. To check the encoding independently, compare `aiken uplc encode --cbor --hex readiness/sum.uplc` with `SCRIPT` using Aiken 1.1.21.

## Three-host Plutus trial

A relay that restarts with millions of UTxOs must restore a much larger snapshot than the one used in our first private trial. We repeated the [combined node workload](#combined-node-results) with **10,734,520 initial UTxOs per node** on three separate Linux VMs. That matches the count in the [mainnet sample](#what-was-checked). Most were dormant 2 ADA enterprise outputs. The initial number of UTxOs says little about which outputs a production workload would touch.

### Three-host results

The producer in Quebec and the receivers in Latvia and India agreed on 1,026 signed headers spanning four accelerated private epochs. The [checker](../readiness/sites_report.py) reproduced all 1,026 commitments. It also derived all 2,875 starting pool weights from the private genesis. The 291 payments into delegated stake in epoch zero increased active stake by 29,100 ADA in epoch two. The checker matched every pool in that distribution. Later roots use the node's observed weights.

Both runs submitted the same 8,919 signed transactions including 2,230 Plutus V2 spends. Both producers rejected the incorrect redeemer. We stopped the India relay at height 832 in the enabled run. The producer moved from height 840 to 905 while the relay process was down. The relay restored a snapshot and reached height 1,055. The checker matched its observed tip and stake against the producer. The common measured prefix ends at height 1,025 in both runs.

| Local interval | Upstream p99 | Enabled p99 | Difference | Peak RSS change |
| --- | ---: | ---: | ---: | ---: |
| Quebec forging | 1.730 ms | 1.980 ms | +0.250 ms | +0.394% |
| Latvia validation | 32.181 ms | 32.531 ms | +0.350 ms | −0.038% |
| India validation | 22.288 ms | 34.734 ms | **+12.446 ms** | +0.019% |

**The India comparison missed the 1 ms target.** A check after the run found a similar gap before the outage. Across heights 0 through 829, p99 was 22.612 ms upstream and 34.734 ms enabled. In that interval 10 upstream and 32 enabled observations exceeded 20 ms. Excluding the restart alone would not resolve the miss.

Each p99 uses 1,026 intervals on the same machine. We measured forging from mempool snapshot to forged block and validation from the start of the ledger push to the valid candidate event. We used the nearest rank and subtracted the upstream p99. Peak RSS is the largest child high-water mark per role including startup and the edge restart. These figures exclude propagation time. We did not measure cold synchronization.

The [records](readiness/sites/summary.json) cover one pair. We ran the optimized build first. We added the upstream control after the enabled run. The control reused the private signing keys and genesis allocations with a later start time. The blocks differed in slot and packing. Each node used two GHC capabilities and a 32 GiB heap cap. The hosts reported zero guest swap. We could not establish exclusive hardware access or physical host swap status. Compilation and separate fault tests overlapped parts of the runs. The experiment cannot isolate the effect of the commitments or establish any confidence bound.

SSH tunnels carried real inter-host traffic. The median of the short round-trip probes in the enabled run was 161 ms to Latvia and 214 ms to India. The upstream figures were 189 ms and 208 ms. These are observations of the tunneled paths. The topology had a single producer, 10 ms slots and 14,000 slots per epoch. The single [script](../readiness/sum.uplc) and chained payments exercise a narrow range of ledger behavior.

### India relay latency

**All 22 extra intervals over 20 ms occurred in the first 700 blocks.** The India relay was already slower before the planned outage at height 830. The full comparison still misses the p99 target by a wide margin. This is an exploratory analysis of the [original pair](#three-host-results).

| Heights | India above 20 ms, upstream → enabled | India p99, upstream → enabled | Matched bodies | Median change in India | Median change in Latvia |
| --- | ---: | ---: | ---: | ---: | ---: |
| 0–699 | 8 → 30 | 22.612 → 34.734 ms | 402 | +2.978 ms | +0.040 ms |
| 700–829 | 2 → 2 | 21.535 → 22.076 ms | 67 | +0.022 ms | −0.119 ms |
| 830–1,025 | 3 → 3 | 22.288 → 39.680 ms | 99 | −0.033 ms | +0.035 ms |

The first two columns use every interval. For the medians we paired unique nonempty block body hashes within each range. The [checker](../readiness/site_latency.py) reconstructs the bodies from the signed transactions. Matching holds the body fixed but allows different slots, headers, ledger states and machine conditions. Only 568 bodies matched, covering 4,221 transactions. Across heights 700–1,025 the median matched difference in India was −0.024 ms. **The p99 difference for all 326 blocks there was still +5.147 ms.** Four observations determine which interval ranks at p99 in that range.

Before height 700, each run had 28 blocks with at least ten script spends. In India, 24 exceeded 20 ms with commitments and five did upstream. Only six of those bodies matched. We chose this grouping after seeing the data. A slowdown was also visible on the 81 matched bodies without scripts, where the median increase was 1.741 ms. Even empty blocks went from a median of 0.523 ms to 1.838 ms. None of the six blocks crossing an epoch boundary exceeded 20 ms in India.

![India to Latvia validation time ratio by block height for both runs](figures/sites.svg)

Within each run the two relays validated the same signed blocks. The plot groups their time ratios into consecutive sets of 50 blocks with 26 in the last set. A change in either relay affects the ratio. The upstream ratio also exceeded 2.5 in two ranges before height 700.

We fitted one change in the mean log ratio separately for each run. We tried every split leaving at least 10% of blocks on either side and minimized squared error. Both fits selected height **702**, even when restricted to heights 0–829. Over the full run the geometric mean ratio fell from 2.35 to 0.63 with commitments and from 1.00 to 0.59 upstream.

The private network allowed rollbacks of `k = 700` blocks. Once the chain exceeds [that window](https://github.com/jtranq/ouroboros-consensus/blob/66f6aaac24f1a6429d021df9703d3cccef602ae2/ouroboros-consensus/src/ouroboros-consensus/Ouroboros/Consensus/Peras/Weight.hs#L361-L375), the [database can copy older blocks and trigger ledger work](https://github.com/jtranq/ouroboros-consensus/blob/66f6aaac24f1a6429d021df9703d3cccef602ae2/ouroboros-consensus/src/ouroboros-consensus/Ouroboros/Consensus/Storage/ChainDB/Impl/Background.hs#L267-L285). This gives us a hypothesis to test. We did not record when those tasks ran, garbage collection pauses or CPU placement. The enabled run entered epoch two at height 653. Its [16-pool batches](https://github.com/jtranq/ouroboros-consensus/blob/66f6aaac24f1a6429d021df9703d3cccef602ae2/ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Ledger/Commitment.hs#L77-L93) would span both sides of the change.

#### Cost of the commitment functions

We ran the [Haskell library](../scripts/SiteTiming.hs) on the enabled trace using an Apple M5 and GHC 9.6.7. Each of 12 fresh processes consumed all 1,026 transaction ID lists and four active distributions of 2,875 pools. All block and stake roots matched. The median of the 12 per-process p99s was **0.051 ms** for the transaction root plus parent and **0.016 ms** for a pool batch. The last batch includes finalization. The largest individual calls took 0.107 ms and 0.784 ms respectively.

The [record](readiness/site-latency/summary.json) includes a preliminary direct GHC build at `-O2` with the same median p99s. Its largest pool batch took 1.064 ms. The main run used the standard Cabal library build. Swap was enabled on the Mac. The swap counters did not change during either series. Inputs were decoded before timing. These calls omit ledger access, transaction ID extraction, script execution and the rest of block validation. They cannot bound the cost in the Linux node or explain the India result on their own.

Check both retained series with `python3 scripts/check_review.py --evidence site-latency`. To repeat the Cabal series with the [native prerequisites](#reproduce-the-pilot), use a new output directory.

```sh
bash devnet/build.sh .work/site-library lean-relay --library
python3 readiness/site_latency.py .work/site-measurement --measure .work/site-library/SiteTiming
```

#### Rollback limit experiment

We [fixed this design](https://github.com/jtranq/cardano-consensus-commitments/commit/ef161946c6be66816d4505c17d95de1067e65b92) before the Linux measurements. Reforge the 1,026 block bodies from the enabled India trial under `k = 400` and `k = 700`. Use slots 0–1,025, one 14,000-slot epoch, the same 2,875 active weights and no dormant outputs. This keeps all 8,919 signed transactions including 2,230 script spends and avoids both reward windows. Changing the limit changes the genesis hash and therefore some signed header fields.

Use a new database per process. Balance upstream twice, disabled and enabled in four orders per limit. Alternate which limit goes first. Repeat the design with diagnostic builds. Retain every block in the primary p99 from the first ledger push through candidate validation. Compare the enabled p99 with upstream, and the repeated upstream p99 with the first. Report signed differences in milliseconds for every pair. Keep the original target of less than 1 ms.

To test for a step at each limit, pair the same heights across limits within each order and arm. Compute the geometric mean of validation time on the chain crossing its limit divided by time on the other chain in each of two 100-block windows immediately before and after height `k`. Report the percentage change in that ratio. Apply the same comparison to repeated upstream versus upstream on a single chain to gauge noise. Show where immutable copies and snapshot events actually occur. Record process CPU time, collection overlap and the elapsed time inside the commitment checks separately. Trace probes can perturb timings.

This is a controlled ChainDB diagnostic. It omits the original WAN, full UTxO count, epoch changes and restart. Even a clean result cannot clear a failed live comparison.

#### Rollback limit results

**The first immutable copy followed the rollback limit. The large change in relay speed did not recur consistently.** In all 16 instrumented runs at each limit, the first copy completed with height 400–403 or 700–703 most recently submitted. The database copied 626 and 326 blocks respectively. No snapshot event was recorded. The original live trial lacked these probes, so we cannot attribute its change at height 702 to a copy or a snapshot.

All eight enabled comparisons stayed below the 1 ms target on this workload. The median change in validation p99 was **+0.308 ms against upstream** and **−0.026 ms against the disabled build**. Running upstream twice produced a median difference of +0.290 ms. Its largest increase exceeded the largest enabled increase. The disabled build exceeded upstream by 1.014 ms in the last pair. These eight pairs on one VM cannot bound production performance.

The first numeric column after the round gives the upstream p99. The other columns give differences between p99s in milliseconds. The [traces and summary](readiness/window/summary.json) retain run order and all 64 processes, including 32 separate diagnostics.

| Limit | Round | Upstream | Repeat − upstream | Disabled − upstream | Enabled − upstream | Enabled − disabled |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 400 | 1 | 24.457 | +0.877 | +0.726 | +0.568 | −0.158 |
| 400 | 2 | 25.351 | +0.229 | −0.183 | −0.549 | −0.366 |
| 400 | 3 | 25.190 | +0.863 | +0.171 | +0.305 | +0.133 |
| 400 | 4 | 25.391 | −0.754 | −0.276 | +0.211 | +0.487 |
| 700 | 1 | 25.126 | +0.350 | +0.402 | +0.312 | −0.091 |
| 700 | 2 | 25.257 | −0.312 | +0.201 | +0.532 | +0.331 |
| 700 | 3 | 25.591 | −0.519 | −0.094 | −0.055 | +0.039 |
| 700 | 4 | 25.095 | +0.546 | **+1.014** | +0.832 | −0.182 |

The change in the matched time ratio across the limit ranged from −22.0% to +12.6% at 400 and −13.7% to +13.1% at 700 across the four primary arms and four orders. Its median was −4.0% and −3.9% respectively. Even comparing upstream against itself yielded −10.7% to +3.3% and −7.6% to +7.4%. The observations share machines and blocks. Treat the ranges as descriptive.

Across the eight enabled diagnostic runs, the median per-run p99 for comparison plus preparation was 0.075 ms. The maximum p99 was 0.077 ms. We also inspected the slowest 11 blocks per run after measuring them. The two probes together took at most 0.413 ms on those 88 observations. Collection overlap reached 24.362 ms. This does not isolate indirect costs such as changes in allocation or collector scheduling.

The India VM exposed an Intel Core i9-10900X. We pinned two guest CPUs and observed zero guest swap with five stolen ticks in 86,103. Guest isolation cannot establish exclusive physical hardware. The rental lasted about 48 minutes including builds at US$0.441/hour. Estimated cost including traffic was **US$0.36**. Check the published records with `python3 scripts/check_review.py --evidence window`.

#### Reproduce the rollback limit experiment

Use the [Linux setup](#reproduce-the-repeatability-test) through the upstream build and the isolation probe. Retain `base`, `cpus` and `py`. Run from the repository root on a local filesystem. Keep the two ordinary binaries. The `--window` option creates additional binaries for diagnostics only.

```bash
set -eu
bash devnet/build.sh "$base/lean-relay" lean-relay
for mode in upstream-relay lean-relay
do
  bash devnet/build.sh "$base/$mode" "$mode" --window
done
fixture="$PWD/results/readiness/window"
"$py" readiness/window_inputs.py "$fixture"
work=$(mktemp -d "$base/window.XXXXXXXX")
sudo bash readiness/qualify.sh "$(id -un)" "$cpus" "$work/output" "$py" \
  window "$fixture" "$base/upstream-relay" "$base/lean-relay"
"$py" readiness/window_trial.py "$work/output"
```

To create new signatures, use a new fixture directory and run `"$py" readiness/window_inputs.py "$fixture" --generate "$cli" "$base/lean-relay/relay-meter"` with Cardano CLI 11.7.0.0. The [input checker](../readiness/window_inputs.py) verifies all body hashes against the earlier private chain and reconstructs the expected commitments. ChainDB validates signatures on replay. A record check alone does not rerun the node.

The [meter](../readiness/window-meter.patch) samples process CPU immediately before the push and valid markers. It includes background threads and both runtime capabilities. Garbage collection overlap comes from the union of runtime event intervals. The [ledger probes](../readiness/window-ledger.patch) bracket the comparison of expected and supplied roots and evaluation of the next preparation step. They include probe overhead. Immutable copy timestamps mark completion. The reported height is the most recently submitted block at that point. Snapshot events are separate. A marker cannot establish how long a background task occupied a core.

### Rejection and recovery at full UTxO count

The Quebec guest ran the [fault tests](readiness/sites/faults/faults.json) on separate loopback networks with the same optimized executable and initial output count. The validator rejected an upstream block missing the commitment and a signed block carrying the wrong network's root. Each test used an empty first block. Neither invalid chain was adopted. The offline check reconstructs the expected and supplied roots and matches each signed header hash to the validator's recorded rejection.

The [first attempt](readiness/sites/interrupted/submission.json) timed out while submitting transactions on the short fork. Its first three blocks contained 62 transactions. The client used a 15-second response deadline. With 600 ms slots the 2% producer can wait much longer for another block. We retained both rejection records and reran the suite with a 432-second response limit for fork submission. This changed only the test client.

On the retry each branch included 222 transactions and 56 Plutus spends. The short branch had 59 blocks and the long branch had 1,075. They shared two blocks. Payments increased delegated stake by 2,700 ADA on the losing branch only. After two epoch transitions the short node rolled back **57 blocks** and adopted the longer chain. The winning tip and active stake root survived another restart. The checker derives each branch's final pool weights from the initial balances and payments. Neither branch earned new stake from rewards in this fixture.

The archived checks verify payment signatures, body and header hashes, pool roots and signed chain links. They rely on the nodes for KES verification and script execution. The invalid blocks and competing forks were separate from the live three-host workload. Sustained multi-producer traffic, varied scripts, realistic state access, recovery under that load and repeated controlled performance measurements remain open.

### Startup and cost

The [embedded](readiness/sites/boot/embedded.json) stock node probe answered the first three-output query in 461 seconds with a peak RSS of 16.3 GiB. The [streamed](readiness/sites/boot/streamed.json) probe took 182 seconds and 6.5 GiB. Both used the official Linux 11.2.4 binary. The two heap limits were 51 and 40 GiB and both runs shared the builder with compilation. These are sizing observations. All full trials used the ledger's existing hashed initial funds file. Nodes queried three dormant outputs per site. The offline generator rechecks the complete emitted allocation count and hashes.

We estimate [US$1.04 in rentals and traffic](readiness/sites/cost.json) including builds, the interrupted attempt and cleanup. The producer ran for 2.18 hours at US$0.212 per hour. The two receivers each ran for about 48 minutes at US$0.340 and US$0.360 per hour. Those rates include disk. We priced each guest's combined non-loopback traffic at the higher of its upload and download rates. This is an estimate before tax. The research rentals do not measure recurring operator costs.

### Reproduce the three-host trial

Run `python3 scripts/check_review.py --evidence sites` with the [Python dependencies](../requirements.txt) to verify the retained records. Run `python3 readiness/sites_report.py results/readiness/sites --regenerate` to expand and count the allocations and compare the genesis hashes. Allow 1 GB of temporary space. This check writes the files one at a time.

For a fresh trial use three Linux guests with swap disabled. We used x86-64 KVM guests with 98 GiB for the producer and 49 GiB per receiver. The node used two GHC capabilities and a 32 GiB heap limit. Build on the producer with the [native prerequisites](#reproduce-the-pilot). Copy the two honest binaries, their runtime libraries and the CLI to both receivers. Confirm their SHA-256 digests match. Run the scripts from the same checkout on every guest. Set `cli` to the path to Cardano CLI 11.7.0.0 and `base` to a new private directory on each guest.

```sh
mkdir -p "$base"
JOBS=14 bash devnet/build.sh "$base/lean" lean --negative
JOBS=14 bash devnet/build.sh "$base/upstream" upstream
```

To reproduce just the stock startup tests, run `python3 readiness/candidate_boot.py "$stock" "$cli" embedded.json --heap-mib 52224` with the official Linux cardano-node 11.2.4 release. Repeat with `streamed.json --heap-mib 40960 --stream`. These two probes use fresh keys and a different heap cap. Both overlapped compilation.

Use a private SSH connection from each receiver to the producer. Forward receiver loopback ports `24101`, `24102` and `24201` to producer loopback ports `24100`, `24102` and `24200` respectively. These carry Cardano traffic, the current public tip and round-trip probes. Start the producer first. Prepare the network on the producer and copy **only** the public `config.json` and `*-genesis.json` files from `$base/live/network` to the same relative directory on both receivers before starting the nodes. Each site expands the same output set locally. Keep the generated keys on the producer.

```sh
python3 readiness/candidate_sites.py prepare "$base/lean/honest" "$cli" \
  "$base/live" "$base/live-out" --heap-mib 32768 --delay 360
```

Set `role` to `producer`, `relay` or `edge` on the corresponding machine. Launch all three within the startup window. Increase the preparation delay on slower hosts. After both receivers print `Finished`, run `touch "$base/live/release"` on the producer. The producer keeps serving the chain until then.

```sh
python3 -u readiness/candidate_sites.py "$role" "$base/lean/honest" "$cli" \
  "$base/live" "$base/live-out" --heap-mib 32768
```

Repeat with fresh working directories `control` and `control-out` in place of `live` and `live-out`. Use `upstream/honest` and add `--repeat "$base/live"` to the preparation command. This copies the disposable private seed locally to reproduce the signed payments. Use `control/release` for the second run. Collect the files from the three output directories for each arm under `$out/live` and `$out/control`.

Run the following on the producer. The rejection and fork tests use separate databases. Allow at least an hour. The 600 ms slots leave time for cold starts within the forecast window. The three pools hold 2%, 45% and 53% of stake. The last pool stays offline. The fork needs two 2,400-slot epochs for the stake change to become active.

```sh
python3 -u readiness/candidate_faults.py "$base/lean/honest" "$cli" \
  "$base/upstream/honest" "$base/lean/incompatible" "$out/faults" \
  --outputs 10734520 --heap-mib 32768 --fork-slot-ms 600
python3 readiness/sites_report.py "$out" --export
```

## Removing per-block replay exports

### Comparison fixed before replay

Per-block timings, CSV output and pool exports add work to the historical analyser. To measure how much of the difference remains without them, run eight processes in one guest on the same mainnet input. Use epochs 640 through 669 and the [Linux replay environment](#reproduce-the-linux-comparisons). Fix the runtime at `-N1 -A64m -xn -F2`. Keep heap events and external process sampling in both modes.

Use one `aggregate-replay` executable. D disables commitments and E enables them. Run D/E without exports, E/D with the original records, E/D without exports and D/E without exports. Report enabled relative to disabled within each pair for peak RSS, cumulative allocation, maximum residency and replay time. Keep the records pair separate. A single pair with records cannot establish the effect of instrumentation on peak RSS.

With exports off, start with 32 zero bytes and update a running BLAKE2b-256 digest with the preceding digest, the big-endian 64-bit slot and the root on each block. Substitute 32 zero bytes in D. Check both counts and final digests against the Python reconstruction of all 638,103 slots and roots. With exports on, use the existing per-epoch comparisons. Keep every result including interruptions and threshold misses.

This tests the historical adapter. Both arms pay for the final audit digest in the runs without exports. The comparison cannot measure validation p99 without per-block timing, live synchronization or the full cost against upstream.

### Interrupted export comparison

**Removing per-block exports did not prevent another large peak memory difference.** In the first pair peak resident memory rose 7.65%. In the second export-free pair it rose 0.74%. The largest of the three identical disabled peaks was 14.11% above the smallest. The observations cannot establish how much memory a deployed node would add.

| Mode and order | D peak (MiB) | E peak (MiB) | Peak RSS | Replay time | Allocated bytes | Maximum residency |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| No exports D/E | 15,201.1 | 16,364.1 | +7.651% | +0.360% | +0.727% | +9.079% |
| Original records E/D | 16,228.1 | 15,982.2 | −1.516% | −2.119% | +0.088% | −1.834% |
| No exports E/D | 16,411.3 | 16,532.2 | +0.737% | +7.390% | +0.727% | +5.231% |
| No exports D/E | 17,346.0 | Unknown | | | | |

Changes are enabled relative to disabled in the same executable. Allocation sums all bytes allocated over the run. Maximum residency is the runtime's largest sampled live heap. Neither is the operating system's peak RSS. The two export-free pairs each allocated about 53 GB more cumulatively with commitments. The records pair allocated about 6.54 GB more. Both modes differ in what data they force and when. The figures cannot isolate a cache cost or explain the original 8.43% increase against upstream.

The guest had 48 GiB RAM and reported a Ryzen 9 7950X. We disabled guest swap and reserved two guest cores. The first pair's two audit digests matched the expected values. After seven completed processes, the controller entered low-power sleep while monitoring the eighth. The rental expired before retrieval. The last enabled result is unknown. The queued Linux recovery and network trials have no surviving results from this rental. The provider reported **US$5.663** for compute and disk.

The [transcribed console counters](readiness/interrupted-aggregate/observations.json) are the only surviving measurements. Run `python3 scripts/check_review.py --evidence interrupted-aggregate` to recalculate the differences. The raw logs, per-process archives and continuous monitoring samples were lost. We cannot independently recheck the work performed or rule out interference. **This pilot is excluded from the acceptance tests.**

### Frozen node comparison

If time permits after replay, repeat the [three-arm comparison](#comparison-fixed-before-measurement) with the [pinned candidate](../review/manifest.json) named `resume` and the same upstream source. Keep the six permutations for each workload, the original measurement windows and thresholds. Report enabled versus upstream first. Show disabled controls and incomplete rounds separately. This uses signed blocks and a private network with simulated delays on one guest. It does not exercise a full mainnet UTxO set or geographical links.

### Full-size test on one guest

After the small comparison, reuse the two binaries for one private Plutus pair if the time budget permits. Use a separate database for each node and the same hashed file of 10,734,520 initial outputs within each arm. Run `resume` first and upstream second. Reuse the signing keys locally to offer identical transaction bytes and discard them after the runs. Start each chain with a 450-second lead. Limit each node to a 12 GiB heap and pin it to two guest CPUs. Use separate 100 Mbit/s proxies with target round trips of 90.84 and 209.39 ms. Probe a separate connection with the same delay settings.

Use the [three-host workload](#three-host-plutus-trial) and comparison rules. Measure the first 1,026 blocks or through the second stake rotation if later. Stop the distant relay after it reaches block 830. Wait for at least 64 more blocks after shutdown before restarting it. Verify the signed chain, active pool weights, valid transfers, invalid script rejection, snapshot use and recovery. Compare process peak RSS and p99 by role. Show how many blocks were timed for each relay. This test shares guest resources and most of the outputs never move. One pair cannot establish confidence bounds.

If time remains, repeat the separate [250,000-output live and competing fork checks](#reproduce-the-combined-node-trial) with the same binaries and a producer that signs a wrong root. This smaller fixture can check invalid headers and rollback under script traffic. It cannot establish rejection and fork recovery at the larger scale.

### Frozen node recovery

**The same candidate executable passed live stake rotation, snapshot recovery, invalid header rejection and a competing fork test.** Each node started with 250,000 UTxOs on a single macOS arm64 machine. The [signed inputs and results](readiness/resume-recovery) cover three distinct scenarios. The Mac used swap. We draw no performance conclusions from this run.

The three live nodes agreed on 1,026 blocks spanning epochs zero through two. The network processed 8,919 transactions including 2,230 Plutus V2 spends. It rejected the signed spend with an incorrect redeemer. Active stake increased by 30,300 ADA in epoch two. The distant relay stopped at block 828. The producer reached 894 before the relay restarted. The relay replayed its snapshot and caught up to block 1,025.

In separate tests, the validator rejected the first block from the unmodified producer and a producer that signed a root for the wrong network. Each competing branch included 222 transactions and 56 script spends. Only the losing branch moved 2,700 ADA into delegated stake. Two common blocks preceded the split. After two epoch changes the node rolled back 69 of 71 blocks, adopted the 668-block chain and retained its tip and active stake after a restart.

The [checker](../readiness/sites_report.py) regenerates the initial allocations, checks payment signatures, recomputes block and commitment hashes and reconstructs pool weights from genesis and payments. It matches each rejected header to the validator's recorded error. The nodes perform KES verification and script evaluation. The test uses one script and delayed loopback connections.

The first live attempt timed out while stopping the relay at batch 830. A separate short cluster had also timed out during shutdown. The successful live repeat used the node's shutdown pipe on macOS. An earlier 18,000-output rehearsal of the larger network driver reached the target height but failed while reading unavailable Linux counters on macOS. A local check without Linux measurements then completed. Neither rehearsal contributes to the figures above.

To repeat this run, follow the [combined node commands](#reproduce-the-combined-node-trial) through `candidate_faults.py` with `resume` in place of `lean`. Use the unmodified 11.2.4 release as `stock`. Generate the report with `python3 readiness/sites_report.py "$out" --recovery --export`. To check the published evidence without starting nodes, run `python3 scripts/check_review.py --evidence resume-recovery`.
