# Restoring the epoch 639 checkpoint

The [pinned checkpoint](../readiness/inputs.sha256) at slot 191116786 is the final block of epoch 639. The 11.1.0 release restored the original state. The 11.2.4 release restored a [fixture-specific conversion](../readiness/v2_predecessor.py) and validated the same first 1,066 blocks of epoch 640. This experiment changes no node, ledger or network rules.

The [extended control](replay-evidence.md#independent-control-from-the-unmodified-checkpoint) subsequently reproduced all 638,103 observations from the unchanged checkpoint on 11.1.0. The results below cover the initial conversion experiment.

## Scope of the agreement

Both stock analysers ran `LedgerApply` on all of immutable chunk 08848. They reached slot 191138349 and block 13,611,223, with 5,225 transactions, 5,277,965 transaction bytes and 669,323,655,858 execution steps. We checked slot, gap, block bytes and transaction count against the original disk blocks. All six deterministic fields matched between versions in order, including transaction bytes and execution steps. The older analyser does not report the two table-read timing fields. The reader requires each version's exact column names and widths.

| Input | Observations | Log | Wall time including restore |
| --- | --- | --- | ---: |
| Original, 11.1.0 | [TSV](../results/qualification/predecessor/11.1.0.tsv) | [RTS](../results/qualification/predecessor/11.1.0.log) | 127.701 s |
| Converted, 11.2.4 | [TSV](../results/qualification/predecessor/11.2.4.tsv) | [RTS](../results/qualification/predecessor/11.2.4.log) | 124.890 s |

These are single observations from different releases. They cannot measure the overhead of commitments. The [machine-readable result](../results/qualification/predecessor-639.json) fixes the two binary identities, converter, outputs and observation digest. An independent reader of each credential layout reconstructed all current and forecast pool rows, including zero balances. They matched key for key, stake for stake and VRF hash for VRF hash. The forecast root also matched the [earlier epoch 640 reconstruction](../results/qualification/distributions.json).

| Snapshot | Credential entries | Eligible pools | Zero balances | Active lovelace |
| --- | ---: | ---: | ---: | ---: |
| Set | 1,318,231 | 2,873 | 152 | 21,649,084,080,832,161 |
| Mark | 1,318,158 | 2,875 | 152 | 21,428,692,770,431,788 |

The matching block tip identifies the same input chain. Block validation and these six CSV fields cannot establish equivalence of every field of the final ledger. The archive and file pins provide reproducibility only. Independently authenticate the starting point and compare to a native restore before considering any production import. The normal [release replay](qualification.md#run-on-an-admitted-replay-host) still requires its own preparation from genesis.

## Failed restores and minimal edits

The stock analyser discarded the bad snapshot in a disposable database, fell back to genesis and failed while looking for `00000.primary`. Verbose mode traced the fallback without the decoder cause. Running the stock `snapshot-converter` on separate copies located three distinct errors. Positions below are reported by the decoder in the respective input files.

| 11.2.4 input | Error position | Interpretation |
| --- | ---: | --- |
| [Unchanged state](../results/qualification/predecessor/original.log) | 252 | The Shelley state contains four fields. The decoder accepts three. |
| [Only the Shelley envelope edited](../results/qualification/predecessor/envelope.log) | 2,720,037 | The first live pool record has ten fields. The pinned decoder takes eleven. |
| [Pool, mark and set edits included](../results/qualification/predecessor/no-go-wrapper.log) | 432,632,069 | The go snapshot also needs a singleton wrapper. |

The experiment accepts only the exact SHA-256 of the state, metadata and tables. It checks the original metadata CRC, edits encoded fields at pinned positions and requires an expected SHA-256 for every output variant. No credential balances or original key bytes are re-encoded.

1. Remove the absent final Peras round from the Shelley state. The enclosing two-field extended state is still supported by the [consensus decoder](https://github.com/jtranq/ouroboros-consensus/blob/0321b5ae88ea871e315998efb657fd3ceed42585/ouroboros-consensus/src/ouroboros-consensus/Ouroboros/Consensus/Ledger/Extended.hs#L461-L504).
2. Insert an absent BLS key after the VRF hash in 2,940 [live pool records](https://github.com/jtranq/cardano-ledger/blob/3dda9d90611784ff3db012c375a184f548c2d898/libs/cardano-ledger-core/src/Cardano/Ledger/State/StakePool.hs#L220-L267). Apply the corresponding [snapshot codec](https://github.com/jtranq/cardano-ledger/blob/3dda9d90611784ff3db012c375a184f548c2d898/libs/cardano-ledger-core/src/Cardano/Ledger/State/SnapShots.hs#L280-L312) to 2,940 mark, 2,940 set and 2,928 go entries.
3. Wrap mark with epoch 639 and committee size zero. Wrap set with an empty committee and go in a one-element list. These defaults apply to this pre-Dijkstra fixture.
4. Recompute the metadata checksum with [crcOfConcat](https://github.com/jtranq/ouroboros-consensus/blob/0321b5ae88ea871e315998efb657fd3ceed42585/ouroboros-consensus/src/ouroboros-consensus/Ouroboros/Consensus/Util/CRC.hs). The 2,050,791,195-byte table file must retain its original hash.

The converted state grew by 11,755 bytes. No CIP wire change follows from a storage format mismatch. For maintainers, reporting the first failed snapshot decoder and offset before attempting genesis replay would make failures easier to diagnose. The experiment uses disposable copies because the upstream restore can remove an unreadable snapshot.

## Reproduce both stock controls

Run on Linux amd64 with the [Python dependencies](../requirements.txt), curl, tar and an authenticated GitHub CLI. The script checks every executable and configuration file and downloads the pinned archive and five immutable chunks. To run offline after preparing the releases, add `--cache "$CACHE"` with `start.tar.zst` and the pinned files under `downloads/`.

```sh
set -eu
work=$(mktemp -d)
for version in 11.1.0 11.2.4; do
  here="$work/$version"
  mkdir -p "$here/config"
  gh release download "$version" -R IntersectMBO/cardano-node \
    -p "cardano-node-$version-linux-amd64.tar.gz" -O "$here/tools.tgz"
  if [ "$version" = 11.1.0 ]; then
    pin=c159246f75d7dce5b6df0e19ffbef4240ed42a40d670a4036292247ed0dd5590
  else
    pin=fb69ec27ecf7ccaa9b44cdc0d4b3cc1e1a97898947b649a451faa9cd48ed5540
  fi
  echo "$pin  $here/tools.tgz" | sha256sum -c -
  tar xzf "$here/tools.tgz" -C "$here"
  for item in config checkpoints byron-genesis shelley-genesis alonzo-genesis conway-genesis; do
    name="mainnet-$item.json"
    gh api "repos/IntersectMBO/cardano-node/contents/configuration/cardano/$name?ref=$version" \
      -H 'Accept: application/vnd.github.raw+json' > "$here/config/$name"
  done
done
python3 -u readiness/v2_predecessor.py "$work/trial" \
  --legacy "$work/11.1.0/bin" "$work/11.1.0/config" \
  --current "$work/11.2.4/bin" "$work/11.2.4/config"
```

## Thirty-epoch diagnostic

Select `import_replay` in [Candidate lifecycle](../.github/workflows/candidate.yml) or use the [private build steps](activation.md#candidate-and-negative-controls) with `V2_LATE_CONTROLS=true` for the build command and a fresh output directory. This is a separate experiment with a converted bootstrap state. The release qualification checker still requires a preparation receipt, host observations and a native snapshot that cannot be supplied by this diagnostic.

```sh
python3 -u readiness/v2_import_replay.py "$work/history" \
  --build "$BUILD" --suite "$EVIDENCE/suite.json"
```

The [driver](../readiness/v2_import_replay.py) verifies all 604 chunks from 08844 through 09447, including four chunks before the first measured block. It checks the exact node and analyser against the [combined candidate](combined.md). One process must apply 638,103 original blocks across epochs 640–669. The first 1,066 observations must match the stock controls. The independent checker compares all 60 pool maps to credential sums and checks every digest, issuer, epoch tip, promotion and historical transcript. The epoch 670 independent snapshot checks the final forecast. Every v2 digest is hypothetical.

Record the printed report hash separately as `$PIN`. For three days the workflow requests retention of `v2-import-replay`. Extract the downloaded artifact into `$COPY`, then recheck it against the original database, build and suite.

```sh
zstd -d "$COPY/roots.bin.ledger.zst"
python3 -u readiness/v2_import_replay.py "$work/history" \
  --build "$BUILD" --suite "$EVIDENCE/suite.json" --recheck "$COPY" --pin "$PIN"
```
