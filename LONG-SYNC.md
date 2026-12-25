# Synchronization over longer chains

Two fresh peers running the same software took up to 10% longer than one another to sync the same 1,026 blocks in the [fixed schedule trial](SCHEDULE.md). The proposed limit on additional synchronization time is 1%. We need to know how much of that variation remains over a longer chain.

## Design before timing

Use the compact stake cache and keep the [acceptance criteria](READINESS.md) unchanged. Draw 8,192 block demands from the same 30 consecutive mainnet epochs using the existing stratified sampler. Match their transaction counts with 71,511 synthetic signed payments. Approximate their body sizes with metadata. Bracket these batches with two empty blocks. The two chains must have the same body hashes, slots and payment sequence. Require matching active stake at the tip and check the signed commitments against an independent calculation.

Use a single machine. Hold the two frozen sources open after loading their respective chains from block files. Start one fresh peer at a time with an empty database. Allow no snapshot transfers. Use the same two simulated round trips of 90.84 and 209.39 ms with the same jitter and 100 Mbit/s cap. Run all six permutations of baseline, identical baseline and combined commitments on each link. Alternate which link runs first each round. Retain every completed measurement and report host swap activity.

Keep the original timing window from the first read on the link through the peer's valid candidate event for the final block. Compare each run with the baseline in its own round on its own link. Use the median of these six paired percentage changes as the primary estimate on each link. Report the full range and the repeated baseline by the same method. Also compare the combined run to the mean of the two controls in its round to check sensitivity to the choice of baseline.

Measure progress at 1,026 and 4,098 blocks within the same catch-up. Report elapsed time after the first 1,026 blocks separately to check the influence of startup. These checkpoints share a connection and a workload. They are correlated and cannot be counted as additional trials. Compare median absolute differences between the two baseline runs across distances. A small median alone cannot establish a sub-percent effect if baseline variability remains large.

This is a test of measurement precision. A shared host, simulated links and synthetic payments limit what it can establish about live network performance.
