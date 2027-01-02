# Replaying identical signed private blocks

The [mixed-node trials](upstream.md#offline-mixed-node-traffic-audit) exposed a confounder. Two producers given the same transfers chose different slots and packed the transfers differently. To compare two implementations of the same v2 rule, start each binary with identical genesis inputs and exactly the same signed blocks. This removes transaction packing, leader schedule and chain order as sources of differences within a pair. The resulting measurement covers local reconstruction and validation. It cannot measure live forging, network synchronization, fork choice under competing branches or settlement.

## Workloads

| Source | Initial Shelley outputs | Slot, ms | Signed field | Purpose |
| --- | ---: | ---: | --- | --- |
| [Original producer](../results/qualification/forecast/interop/honest.cbor.zst) | 150,000 | 5 | v2 | Replay a chain from the release candidate |
| [Streaming producer](../results/qualification/forecast/interop/stream.cbor.zst) | 150,000 | 5 | v2 | Replay a chain from the optional patch |
| [Combined trial](combined.md) | 10,734,520 | 10 | v2 | Reuse the original full-size producer and relay history |
| [Stock control](../results/qualification/stock-pair/summary.json) | 10,734,520 | 10 | Absent | Test the replay procedure independently on 11.2.4 |

Each workload covers 1,033 blocks across four Conway epochs with 8,919 transactions, 2,230 Plutus V2 spends and 2,875 registered pools. The two v2 binaries can process identical signed blocks. The unmodified release needs its own chain. Do not treat a timing difference between the stock control and a signed run as the CIP's incremental cost.

## Reconstructing the environment

The [input driver](../readiness/fixed_inputs.py) checks both copies of the blocks, the source binary, parent links, counts and original tip. It restores the archived Shelley template, regenerates the entire funds file and verifies both hashes. Each pair uses a single configuration. The replacement Byron file, Alonzo, Conway and Dijkstra inputs under [readiness/fixed](../readiness/fixed) were generated with the same 11.2.4 CLI distribution as the original trials. They contain only public genesis data. The two smaller trials preserved the original node settings. All four recorded genesis hashes from Shelley onward must match.

**Byron limitation.** The original Byron genesis files were not in the public trial records. A newly generated public Byron delegation certificate and balance address are shared by the replay processes. The driver adjusts start time and slot duration per chain. The template contains one bootstrap balance of 3,000 ada. Every hard fork through Conway is configured at epoch zero. This gives reproducible inputs within each replay comparison. Matching the retained signed tip and final pool snapshot cannot establish equality of every historical ledger entry with the original live run.

## Control preflight

On 2 January 2027 the local stock release opened a fresh volatile database containing the complete unmodified control chain. The node reported replay from genesis, one ledger push per signed block, a single valid candidate at slot 54,199 and the original tip at block number 1,032. The full final stake snapshot matched. A separate stock process given the original producer's v2 block file reported an empty volatile store and selected no blocks. This checks an incompatible codec. It does not establish a typed commitment rejection by a v2 validator.

Keep the original [combined receipt](../results/qualification/combined.json) when checking the larger signed source. With GitHub CLI and the repository dependencies installed, `python3 readiness/fixed_inputs.py --retrieve new-network` downloads the ZIP by ID and digest, verifies both node histories, recomputes the report and compresses the public CBOR. Original Actions ZIP availability is time limited.
