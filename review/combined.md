# One candidate across activation, recovery and faults

The [combined run](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53221166956/job/164811891385) used commit [7c4309e](https://github.com/jtranq/cardano-consensus-commitments/tree/7c4309e5f2f530b91ff61f13bba5f339036470d6) on 2 January 2027. The [record](../results/qualification/combined.json) includes the suite manifest, branch summaries, activation examples, measurements and original artifact digests. The [canonical field tests](qualification.md#canonical-commitment-field), both upstream tree checks and all live exercises passed. **The original Actions job failed** when its download step could not find the just-uploaded rejection archive. Its subsequent reconstruction step for that archive was skipped. The partition test ran independently and completed. The [fresh-runner recheck](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53232407980/job/164848310852) then downloaded and verified all five original archives. It reproduced the reports, including the two rejection branches. The reason the archive was invisible just after upload is unknown. This is private integration evidence. Production qualification remains open.

| Identity | SHA-256 |
| --- | --- |
| Honest node | `63f72fd8d985b9715e25df1820f61bef9cbd94af2bb9b97d5e4dda6eee71ccfd` |
| Node build plan | `d87038913c0d313a54ca6a9024e034da1fa2794f76d156e92c254acb22390d8c` |
| Suite | `56920128b364b3c74dfbb1f749973ad1d5f1447a2ff29b659e796dab7463f522` |

The build plan digest stayed the same as the [previous version](qualification.md#full-size-trials-on-one-build), while the node digest changed. A plan alone cannot identify the release. Each private network used new genesis data and keys. Only the validation binary, build plan and CLI are common across exercises. Faulty producers and the diagnostic analyser are separate programs.

## What happened

* The private suite followed 139 blocks. A separate fork dropped 51 blocks and replayed 337 immutable blocks. The three-node workload observed 233 blocks across four epochs. Its delayed relay stopped at height 28 and reached 232. The original job downloaded the private evidence, reproduced it and detected six changed files.
* The [activation exercise](activation.md#signed-candidate) followed 374 blocks across Babbage, Conway and Dijkstra. Two linked payments tested transaction IDs on either side of the successor transition. Validators rejected each of the three format or forecast errors.
* The larger networks each began with 10,734,520 UTxOs and 2,875 pools. Each producer processed 1,024 demand rows, 8,919 transactions and 2,230 Plutus V2 spends across 1,033 blocks. The first two columns below report producer activity. The validators in the two rejection cases deliberately stopped at the last valid parent.

| Exercise | Producer blocks per epoch | Validator observation | Pool openings checked | Changed openings rejected |
| --- | --- | --- | ---: | ---: |
| Restart | 373, 322, 146, 192 | Stopped at 108, recovered through 1,032 | 23,000 | 161,000 |
| Missing field | 344, 335, 154, 200 | Rejected height 679 at slot 28,070 | 23,000 | 161,000 |
| False forecast | 323, 316, 167, 215, 12 | Rejected height 639 at slot 28,208 | 28,750 | 201,250 |
| Partition | 359, 374, 300 | Replaced 59 blocks after five common blocks | 17,250 | 120,750 |

The two faulty producers kept signing descendants after rejection. The proof counts on those branches refer to the independently calculated correct commitments. The validators accepted 6,088 transactions with 1,522 script spends and 5,822 transactions with 1,456 script spends respectively. Neither run recorded a submission retry. On the partition, the discarded branch ended at height 63 in epoch two. The recovering node selected the winning branch and matched the entire measured prefix. The rollback and the unequal stake roots test branch-local state. They do not establish a settlement depth.

The outage run reported producer peak RSS of 6,166,528 KiB, relay process peaks of 5,000,824 and 6,096,224 KiB, and 10,421,912 bytes on the link. The partition reported 5,092,536 KiB for the winning producer and 9,951 and 10,385,377 bytes on the two links. These include normal node costs. There was no paired upstream measurement. The 10 or 20 ms slots, loopback transport, mostly untouched outputs and repeated script limit the scope of inference. The [production study](statistics.md) requires independent host allocations and realistic workloads.

## Recheck the record

Install libsodium and the [Python dependencies](../requirements.txt). The first command uses only the repository. It checks the ten signed examples, the source and binary identities, the recorded trial summaries and the acceptance or rejection observations for internal consistency. It reports the original failed step. It cannot reproduce complete chains from the summaries.

```sh
python3 readiness/v2_candidate.py results/qualification/combined.json
python3 -m unittest discover -s readiness -p test_qualification.py -k CombinedEvidence
```

The [separate workflow](../.github/workflows/recheck.yml) retrieves the original five zip files from the source run on a fresh runner. It checks their exact lengths and SHA-256 digests before extraction. It reprocesses all five archives against the recorded suite, including both rejection branches. The source workflow requested 14 days of retention. GitHub lists expiry on 16 January 2027. Save original zip files independently while available. The research workspace received HTTP 403 at the storage redirect for the activation archive.

```sh
REPO=jtranq/cardano-consensus-commitments
mkdir "$ARCHIVES"
python3 -c 'import json, sys
for artifact in json.load(open(sys.argv[1]))["archives"]:
    print(artifact["id"], artifact["name"])' results/qualification/combined.json |
while read -r id name; do
  gh api "repos/$REPO/actions/artifacts/$id/zip" > "$ARCHIVES/$name.zip" || exit 1
done
python3 readiness/v2_candidate.py results/qualification/combined.json --zips "$ARCHIVES"
```

Use a fresh v2 build for independent live trials. Follow the [activation commands](activation.md#candidate-and-negative-controls), [outage procedure](qualification.md#two-nodes-at-full-utxo-count), [rejection procedure](qualification.md#signed-rejection-during-script-traffic) and [fork procedure](qualification.md#partition-under-script-traffic). Set `V2_LATE_CONTROLS=true` before building. The [candidate workflow](../.github/workflows/candidate.yml) enables all three larger exercises with the full size, late controls and partition inputs. New keys and schedules change individual block hashes, counts by epoch and rollback depth.

## Archive availability

A [later private run](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53256120861/job/164924294639) successfully uploaded artifact `18449154210`. The immediate download reported no artifact for that ID. The REST metadata subsequently returned the expected ID, size 1,866,574 bytes and SHA-256 `d14bfe2b32cc4c84a8a226d6055b5e3d281f0e7ab7f195d47645b273d483bbad`. That job stopped before its activation step. It does not replace the combined trial.

The [candidate workflow](../.github/workflows/candidate.yml) now passes the exact upload ID and digest to the [archive reader](../readiness/restore_artifact.py). The reader uses GitHub CLI with read-only workflow access. It retries HTTP 404, 408, 429 and server errors after 5, 15, 30 and 60 seconds. A permission error, a wrong digest or a missing receipt fails immediately. Only an archive matching the original upload digest is extracted into a fresh directory. The private suite still checks its own independent hash and rejects altered copies.

The [follow-up job](https://github.com/jtranq/cardano-consensus-commitments/actions/runs/53258401082/job/164931529466) recovered the earlier private archive by ID and digest. It rechecked the suite and also downloaded and verified both its new private and activation archives.
