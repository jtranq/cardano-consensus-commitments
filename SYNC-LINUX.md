# Cold synchronization on separate Linux cores

In the [Mac trial](LONG-SYNC.md) the estimated overhead on the 90.84 ms link changed from 1.63% to 0.30% when we used the mean of the two identical controls. The host read from swap during every run. This repeat asks whether the comparison is stable with swap disabled and each process assigned to separate physical cores.

See the [longer three-host trial](WAN-LONG.md) for the compact implementation on two real network routes.

**Median synchronization overhead was below 1% on both simulated links.** The [specified comparison](https://github.com/jtranq/cardano-consensus-commitments/blob/2d922cb758f37dd970f9cacd054b3b62d813e5d0/SYNC-LINUX.md) gave +0.05% on the shorter link and +0.76% on the longer one. Both estimates also stayed below 1% when we used the mean of the two baselines. Four of twelve individual comparisons exceeded 1%. On the longer link the two identical baselines differed by about as much as the proposed limit.

## Synchronization

Each row covers six rounds of three fresh peers. We computed each change within a round before taking the median. The baseline difference column gives the median absolute percentage difference between two runs of the same disabled node.

| Round trip | Baseline difference | Commitments vs designated baseline | Range | Commitments vs mean baseline |
| --- | ---: | ---: | ---: | ---: |
| 90.84 ms | 0.216% | +0.053% | −0.85% to +1.97% | −0.031% |
| 209.39 ms | 0.995% | +0.761% | −1.56% to +2.30% | +0.005% |

![Changes in synchronization time by round, link and checkpoint](results/readiness/linux-sync/paired.svg)

The dark ticks mark medians. The dashed line marks the 1% limit. The comparisons at 1,026 and 4,098 blocks are intermediate observations on the same 36 connections. See the [paired changes](results/readiness/linux-sync/summary.json) and [per-peer measurements](results/readiness/linux-sync/runs.json).

On the shorter link the typical gap between identical baselines fell from 1.487% on the Mac to 0.216% on Linux. On the longer link it barely changed, from 0.988% to 0.995%. Three of the six longer-link comparisons exceeded 1%, including one at +2.30%. Excluding the first 1,026 blocks gave median increases of 0.42% and 0.20% on the shorter and longer links respectively. We retained the full interval as the primary measure.

## Operator costs

The table shows additional costs for the receiving peer over 8,194 blocks. The proxy counted bytes in both directions. Resource counters cover the whole peer process including startup and shutdown. The synchronization criterion measures elapsed time, which includes waiting for network data.

| Round trip | Traffic | CPU time | Time in garbage collection | Peak RSS |
| --- | ---: | ---: | ---: | ---: |
| 90.84 ms | +0.56 MB (+0.70%) | +0.268 s (+1.23%) | +0.043 s | +1.67% |
| 209.39 ms | +0.56 MB (+0.70%) | +0.294 s (+1.18%) | +0.041 s | +0.86% |

Four of twelve peak memory comparisons exceeded 2%, with a maximum of +3.48%. Three of twelve repeated baseline comparisons also exceeded 2%. These measurements cannot establish a reliable memory bound. The time reported for garbage collection comes from the runtime at shutdown. It cannot identify the cause of an individual slow block.

## Checks and interpretation

The independent verifier checked all 71,511 payment signatures and reconstructed the hashes of both chains' block bodies. It reproduced all 8,194 signed commitments using active pool weights obtained from 25 private epoch replays. The ordered block slots and body sizes matched the Mac trial exactly. All 36 fresh peers reached the expected tip and stake root. All 294,984 block timestamps were present.

The [host records](results/readiness/linux-sync/environment.json) and 72 observations around the peer runs showed no swap activity or CPU quota throttling. Maximum proxy lateness fell from 78.1 ms on the Mac to 3.16 ms on Linux. We cannot isolate the contribution of core placement from the other changes between hosts.

The Linux repeat gives more consistent median results across the two baseline choices. Six rounds per link leave substantial uncertainty about a sub-percent effect. More independent rounds on the longer link would help establish how precisely we can measure that effect. The compact build still needs a 30-epoch mainnet replay and a live multi-host trial. This experiment did not measure live forging, relay validation or mainnet script execution. The [acceptance criteria](READINESS.md) remain unchanged.

## Design before timing

Repeat the [published method](LONG-SYNC.md#design-before-timing) on Linux. Keep the [acceptance criteria](READINESS.md) unchanged. The primary estimate is the median of six paired percentage differences in elapsed time relative to the designated baseline on each link. Report the entire range. Also report the median absolute difference between the two identical controls and the result using their mean as the baseline. The threshold for additional synchronization time remains strictly below 1%.

Use the same software revisions, 8,192 sampled block demands, 71,511 private payments, 2,875 initial pool weights, slot schedule and two empty blocks. Generate fresh private credentials. Compare the ordered block body sizes and slots across hosts. The signed header hashes will differ across hosts. Within each trial the two modes must have identical body hashes. Independently check every signed body and commitment. Require each fresh peer to reproduce the expected tip and active stake root.

Keep the two sources open. Run one fresh peer at a time through the same 100 Mbit/s simulated links with the same jitter settings. Use all six orders of baseline, repeated baseline and combined commitments on both links. Record progress at 1,026, 4,098 and 8,194 blocks. Record the interval after 1,026 blocks separately. Keep the original interval from the first proxy read to validation of the last block as the primary measurement. Include all 36 peers.

Use the full advertised allocation on a single Ryzen 9 9950X host. Assign CPU IDs 1 and 2 to the baseline source, 3 and 4 to the enabled source, 9 and 10 to the fresh peer, 11 to the proxy thread and 13 to the driver. Check for shared physical cores using the package and core IDs. The nodes each have two GHC capabilities and a 512 MiB heap limit. Check their thread affinity at startup and before shutdown. Record cgroup counters before and after each peer and check that no swap traffic or CPU quota throttling occurred. Record whole-process CPU and garbage collection times after shutdown using the existing runtime reports.

Affinity limits where these processes run. It does not exclude host services, interrupts or other activity on the same cores. This is one machine with simulated links. Hardware, operating system and scheduling all change relative to the Mac trial. The comparison cannot attribute a difference to any one of them.

## Reproduction

Use the [long chain build instructions](LONG-SYNC.md#reproduction) through the step that creates the fixture. The Linux run used Ubuntu 24.04, GHC 9.6.7, Cabal 3.12.1.0 and the [native libraries](REPRODUCE.md#build-and-acquire-the-fixture). Install the Ubuntu packages `liburing-dev`, `libsnappy-dev`, `protobuf-compiler` and `util-linux` as well. The pinned build includes the protocol and commitment tests.

Use a Linux cgroup v2 allocation with `memory.swap.max` set to `0`. Check `lscpu -p=CPU,CORE,SOCKET` and the CPU mask allowed for your process. Change the eight CPU IDs below to select one hardware thread from each of eight different physical cores. The arguments select the baseline source, enabled source and receiving peer in pairs followed by one CPU each for the proxy and driver. Start in a fresh private directory and keep the temporary signing credentials out of the exports.

```sh
python3 readiness/long_sync.py "$build/scheduled" "$build/honest" \
  "$(command -v cardano-cli)" "$lab/fixture" "$lab/work" "$lab/linux-sync" \
  --linux-cpus 1 2 3 4 9 10 11 13
python3 readiness/long_sync_report.py "$lab/linux-sync" --write
python3 readiness/long_sync_report.py "$lab/linux-sync"
```

To verify the published results without a node, install the [Python dependencies](READINESS.md#reproduce-the-replay) and run the following commands from the repository root.

```sh
out=results/readiness/linux-sync
(cd "$out" && sha256sum -c SHA256SUMS)
python3 readiness/long_sync_report.py "$out"
```
