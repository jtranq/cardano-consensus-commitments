# Full ledger replay on one candidate

The [successful run](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53239807256/job/164872164549) at [79c93b3](https://github.com/jtranq/cardano-consensus-commitments/tree/79c93b365ebac8790082180158e6f74f0b69158b) validated 638,103 consecutive mainnet blocks in epochs 640–669. The observer calculated a v2 commitment for every block. All 60 distributions matched an independent reconstruction from the ledger's underlying credential snapshots. The node, analyser, build plans and link receipts match the [combined private trial](combined.md). The [retained reports](../results/qualification/replay-evidence.json) include per-epoch inputs, proof counts, endpoints, observations and transcript digests.

This meets the [CIP](https://github.com/jtranq/CIPs/blob/c94cc2cb3f04ece726448f1cd6c7baefdd6e8dcc/CIP-consensus-commitments/README.md#acceptance-criteria) replay scope **conditional on the converted epoch 639 starting state**. This job used full header and ledger validation in one process from the checkpoint. It did not validate the earlier chain from genesis. The release performance study still requires [native preparation and host admission](qualification.md#run-on-an-admitted-replay-host). The run gives no production cost bound.

## Results

| Observation | Epochs 640–669 | Native checkpoint, epochs 674–677 |
| --- | ---: | ---: |
| Complete epochs | 30 | 2 |
| Validated blocks | 638,103 | 55,547 |
| Transactions | 5,570,192 | 316,534 |
| Credential rows across both roles | 78,520,634 | 10,328,486 |
| Current and forecast pool openings | 169,924 | 22,456 |
| Changed openings rejected per verifier | 1,189,468 | 157,192 |
| Active pool entries with no observed blocks | 56,853 | 8,504 |
| Observer records with pool maps, bytes | 42,184,736 | 4,193,392 |
| Credential transcript, bytes | 5,401,313,724 | 710,359,037 |
| Analyser elapsed seconds including file hashes | 5,609.623 | 505.684 |
| Peak child RSS, KiB | 10,644,840 | 10,199,180 |

Counts include repeated pools and credentials across roles and epochs. The shorter run starts partway through epoch 674 and ends after the first block of 677. Its last row therefore includes 2,804 pools that did not produce that particular block. The storage figures cover diagnostic output only. The node's encoded extension remains 34 bytes. The process high-water marks cover child processes including preparation. They cannot isolate the cost of the commitment.

### What was compared

1. The [fixture-specific importer](predecessor.md) verified the original state, metadata and table hashes, changed only the identified local codec fields, and checked both full distributions before and after conversion. The first 1,066 rows matched the original 11.1.0 release and the converted 11.2.4 release.
2. The [analyser patch](../readiness/v2-replay.patch) rejects reapplication and fallback to an older checkpoint. For each validated block the observer uses the ticked ledger and the original block body. Its trace contains a calculated digest and, at each first observed block, both complete pool maps and the independently readable set and mark inputs.
3. The checker validated the header links, body hashes, block CRCs and ledger observations against the original immutable chunks. It checked all issuer keys and weights, every transaction root within the combined digest, block ordering, all epoch tips and the [prior reconstruction](qualification.md#historical-transaction-and-commitment-scan). That earlier scan checked all 5,570,192 transaction paths. The 30-epoch replay ties the digest sequence to the applied ledger without repeating that path corpus. The shorter run repeated all 316,534 transaction paths and five negative cases per path under the calculated commitments.
4. At each boundary the [credential reader](../scripts/independent_ledger.py) summed balances and matched all eligible registrations and VRF hashes. The original and independent proof verifiers agreed on every pool proof and seven negative cases per opening. Across the 29 internal handoffs the exported forecast and following active snapshots had identical content hashes and summaries. The epoch 639 forecast matched the first active root. The independent epoch 670 snapshot checked the final forecast.
5. The four [early replacement differences](qualification.md#a-wrong-root-can-pass-every-issuer-check) are resolved in favor of the ledger-derived roots on this history. A changed pool that produced no block still affects the root. Retain those cases as interoperability tests. No extension change is indicated.

## Independent control from the unmodified checkpoint

A separate [stock run](../results/qualification/stock-history.json) used the 11.1.0 release binary on the original epoch 639 state, tables and metadata. The three hashes were unchanged. Its [runtime log](../results/qualification/stock-history.log) records full ledger application through slot 204076791. Both versions reached the same tip. They reported the same ordered observations for every block, including 5,093,139,576 transaction bytes and 601,094,529,623,419 execution steps. The six-field SHA-256 was `043aeea93aa9d01ba1f79ec088f1b2f3c814afc8520153a1b71330861132997e` on both versions. We also joined the stock CSV to the original blocks and checked each epoch's first and last slots, tip and totals.

The stock run took 7,063.347 seconds with 10,101,900 KiB peak child RSS on the workspace's 16 GiB instance. Its process totals for user and system CPU include input preparation. The candidate ran on a different host with instrumentation. No relative speed or memory inference is valid from these numbers. The matching observations extend the [1,066-block conversion check](predecessor.md) across the full historical window. They cannot prove state equivalence for ledger fields the observations never expose.

The [compressed observation file](../results/qualification/stock-history.bin.zst) preserves the six deterministic columns for all 638,103 rows. Decompress with Zstandard. Each fixed-size record contains six unsigned big-endian 64-bit integers in the order slot, gap, block bytes, transaction count, transaction bytes and execution steps. Hash the uncompressed 30,628,944 bytes with SHA-256. The check below recomputes the hash and all epoch totals from this file. It requires no downloaded archives.

```sh
python3 readiness/v2_stock_replay.py
```

To repeat the native run, prepare the [11.1.0 release and configuration](predecessor.md#reproduce-both-stock-controls) and use a fresh directory. The script fetches pinned inputs. To reuse downloads, add `--cache "$CACHE"` with `start.tar.zst` and all 604 original archives under `downloads/`. The second command reads the retained CSV and immutable files again.

```sh
python3 -u readiness/v2_stock_replay.py "$work/stock" --run \
  "$work/11.1.0/bin/db-analyser" "$work/11.1.0/config"
python3 readiness/v2_stock_replay.py "$work/stock" --recheck
```

## Limits and reproducibility

The [shorter replay](mainnet-window.md) used a natively readable checkpoint and matched stock 11.2.4 over all six deterministic CSV fields. Each historical header has ten fields. The historical signatures authenticate the existing headers only. Neither replay shows a mainnet signature over a v2 commitment, establishes settlement or validates a public activation. The [signed private rehearsal](activation.md) supplies separate evidence about activation.

The first attempt failed the analyser identity check. The successful build repeated the extra fault compilations before linking the observer, then recovered the exact earlier executable. The difference between the two builds has not been isolated. Both archive downloads and both reconstructions succeeded on the source runner. The separate workspace received a forbidden response fetching the shorter zip. We recovered the two JSON reports from the job log and checked their exact SHA-256 values against those printed for the files.

A [second runner](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53256120945/job/164924293881) verified all four original archive digests, checked the signed private suite and activation records, and rebuilt both independent historical reports from fresh input archives. This repeated the reconstruction and the full set of checks against the original analyser outputs. It did not execute the Haskell analyser again.

Run the compact checks without the large artifacts.

```sh
python3 readiness/v2_replay_evidence.py
python3 -m unittest discover -s readiness -p test_qualification.py -k V2Replay
```

The compact checks bind the reports to the same candidate and compare the pinned controls, all promotions, historical transcript hashes and proof totals. Recomputing ledger-derived inputs requires the raw traces. The [fresh-runner workflow](../.github/workflows/replay-evidence.yml) retrieves the four original zip archives, checks their lengths and SHA-256 digests, and reconstructs the private, activation and historical reports. Run this locally while the archives remain available.

```sh
mkdir "$ARCHIVES"
python3 -c 'import json,sys
for item in json.load(open(sys.argv[1]))["archives"]:
    print(item["id"], item["name"])' results/qualification/replay-evidence.json |
while read -r id name; do
  gh api "repos/jtranq/cardano-consensus-commitments/actions/artifacts/$id/zip" > "$ARCHIVES/$name.zip" || exit 1
done
python3 -u readiness/v2_replay_evidence.py --zips "$ARCHIVES"
```

The 30-epoch archive has the shortest requested retention, three days. After expiry repeat the [native window](mainnet-window.md#reproduction) and [30-epoch diagnostic](predecessor.md#thirty-epoch-diagnostic) on the same build. Keep the raw artifacts independently for long-term review. A fresh private suite generates different signed blocks, and host timing columns change on every run. Compare the stable chain, ledger and root sequence hashes.
