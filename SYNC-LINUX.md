# Cold synchronization on separate Linux cores

In the [Mac trial](LONG-SYNC.md) the estimated overhead on the 90.84 ms link changed from 1.63% to 0.30% when we used the mean of the two identical controls. The host read from swap during every run. This repeat asks whether the comparison is stable with swap disabled and each process assigned to separate physical cores.

## Design before timing

Repeat the [published method](LONG-SYNC.md#design-before-timing) on Linux. Keep the [acceptance criteria](READINESS.md) unchanged. The primary estimate is the median of six paired percentage differences in elapsed time relative to the designated baseline on each link. Report the entire range. Also report the median absolute difference between the two identical controls and the result using their mean as the baseline. The threshold for additional synchronization time remains strictly below 1%.

Use the same software revisions, 8,192 sampled block demands, 71,511 private payments, 2,875 initial pool weights, slot schedule and two empty blocks. Generate fresh private credentials. Compare the ordered block body sizes and slots across hosts. The signed header hashes will differ across hosts. Within each trial the two modes must have identical body hashes. Independently check every signed body and commitment. Require each fresh peer to reproduce the expected tip and active stake root.

Keep the two sources open. Run one fresh peer at a time through the same 100 Mbit/s simulated links with the same jitter settings. Use all six orders of baseline, repeated baseline and combined commitments on both links. Record progress at 1,026, 4,098 and 8,194 blocks. Record the interval after 1,026 blocks separately. Keep the original interval from the first proxy read to validation of the last block as the primary measurement. Include all 36 peers.

Use the full advertised allocation on a single Ryzen 9 9950X host. Assign CPU IDs 1 and 2 to the baseline source, 3 and 4 to the enabled source, 9 and 10 to the fresh peer, 11 to the proxy thread and 13 to the driver. Check for shared physical cores using the package and core IDs. The nodes each have two GHC capabilities and a 512 MiB heap limit. Check their thread affinity at startup and before shutdown. Record cgroup counters before and after each peer and check that no swap traffic or CPU quota throttling occurred. Record whole-process CPU and garbage collection times after shutdown using the existing runtime reports.

Affinity limits where these processes run. It does not exclude host services, interrupts or other activity on the same cores. This is one machine with simulated links. Hardware, operating system and scheduling all change relative to the Mac trial. The comparison cannot attribute a difference to any one of them.
