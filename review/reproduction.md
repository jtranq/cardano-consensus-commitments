# Reproduction guide

Run commands from the repository root. Use the [current checkout](../README.md#start-reviewing) to check the published files and the [v1 specification](../specification/v1.md) to interpret each proof.

## Verify the example proofs

With Python 3.11 or later, check a transaction and a pool weight across a private epoch boundary. The verifier uses only the standard library. These [signed headers](../results/devnet/boundary.json) supply test anchors. A live client must authenticate the headers independently.

```sh
python3 scripts/verify_v1.py specification/vectors/transaction.json \
  --network 20261224 --slot 199 --epoch 1 --index 0 \
  --root b56de035714a62bcb653cfe82a870843fed8a41b86c2cc682896a588c22dd48b \
  --tx-id f3ca815cea518b5108849fdf5fce98feca4f213ddd37ee2a797d2a17258d05ad

python3 scripts/verify_v1.py specification/vectors/pool.json \
  --network 20261224 --slot 201 --epoch 2 --index 0 \
  --root 530556355b2dfb89fbf159433c3847a8c9245f672c96bb6bd8f5fbab5ae0693c \
  --pool-id 87b1d2eaf2faf7bf433478fddcad5dfa493f207cb938978c9d19ef68 \
  --amount 720004400000000 --total 720004400000000
```

Changing a slot or amount invalidates the proof. The [v1 vectors](../specification/v1.md#conformance-vectors) include multi-pool paths. The older `scripts/verify.py` checks the three-child format.

[Check two private headers across an epoch boundary](../results/benchmarks.md#check-two-headers-without-running-a-node) with Python. The example reconstructs both roots from complete inputs. Its fixed header hash is a test anchor. It cannot establish chain selection or settlement.
