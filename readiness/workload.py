"""Generate isolated test credentials and signed transfers at the measured demand."""

from hashlib import blake2b
import csv
from dataclasses import dataclass
from pathlib import Path
import socket
import struct
import sys
import time

import cbor2
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "devnet"))
from cluster import PAYMENT, command, configure, read, write  # noqa: E402

# Epoch length is kept at 20k slots where k is the security parameter.
K = 700
SLOT = 0.010
EPOCH = 20 * K


def digest(data, length=32):
    return blake2b(data, digest_size=length).digest()


def populate(seed, weights):
    """Assign the largest weights to the signing pools in key order."""
    genesis = read(seed / "shelley-genesis.json")
    if len(weights) < 2 or weights != sorted(weights, reverse=True) or min(weights) < 0:
        raise ValueError("expected observed weights in descending order")
    extra = genesis["extraConfig"]
    pools = extra["stakePools"]["data"]
    signers = []
    for index in range(1, len(pools) + 1):
        key = read(seed / "pools-keys" / f"pool{index}" / "cold.vkey")
        signers.append(digest(cbor2.loads(bytes.fromhex(key["cborHex"])), 28).hex())
    if not signers or len(signers) > len(weights) or set(signers) != set(pools):
        raise ValueError("unexpected signing pool identities")
    online = signers[0]
    params = pools[online]
    funds = extra["initialFunds"]["data"]
    creds = extra["stakeCredentials"]["data"]
    base = next(a for a in funds if len(a) == 114 and creds[a[-56:]] == online)
    recipient = base[-56:]
    (source,) = (x for x in funds if len(x) == 58)
    extra["initialFunds"]["data"] = {source: funds[source]}
    extra["stakeCredentials"]["data"] = {}
    for i, value in enumerate(weights):
        suffix = i.to_bytes(4, "big")
        if i == 0:
            pool, credential, address = online, recipient, base
        else:
            pool = signers[i] if i < len(signers) else digest(b"pool" + suffix, 28).hex()
            credential = digest(b"stake" + suffix, 28).hex()
            address = "00" + digest(b"payment" + suffix, 28).hex() + credential
            if i >= len(signers):
                pools[pool] = {
                    **params,
                    "poolId": pool,
                    "vrf": digest(b"vrf" + suffix).hex(),
                    "accountAddress": {
                        "credential": {"keyHash": credential},
                        "network": "Testnet",
                    },
                }
        extra["stakeCredentials"]["data"][credential] = pool
        if value:
            extra["initialFunds"]["data"][address] = value
    if creds[recipient] != online or len(pools) != len(weights):
        raise ValueError("genesis assignment failed")
    genesis.update(maxLovelaceSupply=45_000_000_000_000_000)
    genesis["protocolParams"].update(maxBlockBodySize=90112, maxTxSize=16384)
    write(seed / "shelley-genesis.json", genesis)
    return source, base, funds[source]


def network(seed, control, root, magic, *, k=K, slot=SLOT, start=None):
    start = configure(seed, root, magic, k=k, slot=slot, byron_seed=control, start=start)
    genesis = read(root / "shelley-genesis.json")
    # With only one real signing pool a small fraction of slots have a
    # producer. Compress time and raise f so the test can span epochs.
    genesis.update(activeSlotsCoeff=0.99, slotsPerKESPeriod=200000)
    write(root / "shelley-genesis.json", genesis)
    config = read(root / "config.json")
    config["ShelleyGenesisHash"] = digest((root / "shelley-genesis.json").read_bytes()).hex()
    config["TraceOptions"]["ChainDB.AddBlockEvent.AddBlockValidation.UpdateLedgerDb"] = {
        "severity": "Debug",
        "maxFrequency": 1000,
    }
    write(root / "config.json", config)
    return start


@dataclass
class Payment:
    tx: bytes
    txid: bytes


def padding(n):
    if n < 60:
        return None
    # Shelley metadata bounds each individual byte string at 64 bytes.
    count, rest = divmod(min(n - 48, 14500), 66)
    payload = [bytes(64)] * count + [bytes(min(64, rest))]
    return cbor2.CBORTag(259, {0: {0: payload}})


def transfers(cli, seed, details, traffic, limit):
    source, recipient, balance = details
    account = seed / "utxo-keys/utxo1"
    txin = command(
        cli,
        "conway",
        "genesis",
        "initial-txin",
        "--verification-key-file",
        account / "utxo.vkey",
        "--testnet-magic",
        read(seed / "shelley-genesis.json")["networkMagic"],
    )
    first, index = txin.split("#")
    prev = bytes.fromhex(first)
    sk = cbor2.loads(bytes.fromhex(read(account / "utxo.skey")["cborHex"]))
    private = Ed25519PrivateKey.from_private_bytes(sk)
    public = private.public_key().public_bytes_raw()
    if int(index) != 0 or digest(public, 28) != bytes.fromhex(source)[1:]:
        raise ValueError("wrong genesis credentials")
    with traffic.open() as f:
        demand = list(csv.DictReader(f))[:limit]
    batches = []
    for row in demand:
        n = int(row["transactions"])
        width = int(row["bodyBytes"]) // n if n else 0
        batch = []
        for j in range(n):
            fee = 1_000_000
            # The first payment in a nonempty batch transfers 100 ADA to an
            # active stake account. All transactions chain through change.
            balance -= fee + (PAYMENT if j == 0 else 0)
            outputs = [{0: bytes.fromhex(source), 1: balance}]
            if j == 0:
                outputs.append({0: bytes.fromhex(recipient), 1: PAYMENT})
            body = {0: cbor2.CBORTag(258, [[prev, 0]]), 1: outputs, 2: fee}
            aux = padding(width - len(cbor2.dumps(body)) - 107)
            if aux is not None:
                body[7] = digest(cbor2.dumps(aux))
            prev = digest(cbor2.dumps(body))
            witness = {0: cbor2.CBORTag(258, [[public, private.sign(prev)]])}
            tx = cbor2.dumps([body, witness, True, aux])
            if len(tx) > 16384 or balance <= 0:
                raise ValueError("transaction outside fixture limits")
            batch.append(Payment(tx, prev))
        batches.append(batch)
    return batches


class Submission:
    """A single local node-to-client connection for the pinned Conway devnet."""

    def __init__(self, path, magic, *, timeout=15):
        self.conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.conn.settimeout(timeout)
        try:
            self.conn.connect(str(path))
            version = 0x8000 + 23
            response = self.exchange(0, [0, {version: [magic, False]}])
            if response[:2] != [1, version]:
                raise ValueError(f"handshake rejected {response}")
        except BaseException:
            self.conn.close()
            raise

    def exact(self, count):
        result = bytearray()
        while len(result) < count:
            part = self.conn.recv(count - len(result))
            if not part:
                raise EOFError("node closed local submission")
            result.extend(part)
        return result

    def exchange(self, proto, item):
        payload = cbor2.dumps(item)
        timestamp = (time.monotonic_ns() // 1000) & 0xFFFFFFFF
        self.conn.sendall(struct.pack(">IHH", timestamp, proto, len(payload)) + payload)
        _, number, size = struct.unpack(">IHH", self.exact(8))
        if number != proto | 0x8000:
            raise ValueError("unexpected local mini-protocol")
        return cbor2.loads(self.exact(size))

    def submit(self, tx):
        response = self.exchange(6, [0, [6, cbor2.CBORTag(24, tx)]])
        if response != [1]:
            raise ValueError(f"transaction rejected {str(response)[:320]}")

    def close(self):
        self.conn.close()
