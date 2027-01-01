"""Recompute historical v2 block commitments from externally supplied election roots."""

from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from hashlib import blake2b, sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import urllib.request

import cbor2

from archive import FIRST, END, INDEX, RECORD, blocks, first_chunk, unpack
import election
import independent_v2 as other
from pair_input import MAGIC, combine, trie
from verify_v2 import Anchor, verify_tx

URL = "https://storage.googleapis.com/cdn.aggregator.release-mainnet.api.mithril.network/cardano-database/immutable/"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def registrations(body, slot):
    """Retain ordered registration certificates, excluding phase-two invalid transactions."""
    stream = BytesIO(body)
    txs = cbor2.load(stream)
    cbor2.load(stream)
    cbor2.load(stream)
    invalid = set(cbor2.load(stream))
    require(stream.tell() == len(body) and all(type(i) is int and 0 <= i < len(txs)
                                             for i in invalid), "invalid tx index or trailing bytes")
    for i, tx in enumerate(txs):
        if i in invalid:
            continue
        # cbor2 can decode tag 258 to a set. Never rely on its iteration order.
        found = [c for c in tx.get(4, ()) if c[0] == 3]
        require(len(found) <= 1, "multiple registrations need ordered decoding")
        if found:
            cert, = found
            require(len(cert) == 10, "unknown registration shape")
            yield [slot, i, other.width(cert[1], 28).hex(), other.width(cert[2]).hex()]


def proofs(ids, paths, context, state, counts):
    anchor = Anchor(*context[:3], context[3].hex())
    require(len(ids) == len(paths), "missing transaction paths")
    for i, (txid, nodes) in enumerate(zip(ids, paths, strict=True)):
        proof = dict(elections=state.hex(), nodes=[n.hex() for n in nodes])
        verify_tx(anchor, i, txid.hex(), proof)
        other.verify_tx(context, i, txid, nodes, state)
        altered = bytes([txid[0] ^ 1]) + txid[1:]
        for fn, args in ((verify_tx, (anchor, i, altered.hex(), proof)),
                         (other.verify_tx, (context, i, altered, nodes, state))):
            try:
                fn(*args)
            except ValueError:
                continue
            raise ValueError("altered transaction ID accepted")
        counts[32 + sum(map(len, nodes))] += 1


def fetch(number, folder):
    path = folder / f"{number:05}.tar.zst"
    if not path.exists():
        for attempt in range(5):
            try:
                with urllib.request.urlopen(URL + path.name, timeout=90) as r:
                    data = r.read((128 << 20) + 1)
                require(len(data) <= 128 << 20, "oversized archive")
                path.write_bytes(data)
                break
            except OSError:
                if attempt == 4:
                    raise
                time.sleep(2 ** attempt)
    return path


def scan(epoch, inputs, folder):
    """Process an entire epoch with linked headers and original serialized transaction bodies."""
    with TemporaryDirectory() as temp:
        base = Path(folder) if folder else Path(temp)
        numbers = range(first_chunk(epoch), first_chunk(epoch + 1))
        files = [fetch(n, base) for n in numbers]
        batch = sha256(b"".join(sha256(p.read_bytes()).digest() for p in files))
        require(batch.hexdigest() == inputs["chunks"], f"archive digest mismatch in {epoch}")
        return walk(epoch, inputs, zip(numbers, files, strict=True))


def walk(epoch, inputs, files):
    full = epoch >= FIRST
    if full:
        a, b, stake = [bytes.fromhex(inputs[k]) for k in ("current", "forecast", "stakeRoot")]
        state = other.elections(epoch, a, b)
        require(state == election.consensus(epoch, a, b), "elections")
    previous = None
    chain, legacy, issuers, order = (sha256() for _ in range(4))
    events, counts = [], Counter()
    sizes = Counter()
    total = txs = volume = empty = 0
    for n, path in files:
        chunk = unpack(path, n)
        data, index = chunk["chunk"], chunk["secondary"]
        records = blocks(data, index, n)
        for (header, key, ids, size), (offset, skip, length, *_) in zip(
                records, INDEX.iter_unpack(index), strict=True):
            height, slot, parent = header[:3]
            if previous is None:
                first, first_slot, ancestor = height, slot, parent.hex()
            else:
                require(parent == previous and height == last + 1 and slot > last_slot,
                        "discontinuous block sequence")
            previous, last, last_slot = key, height, slot
            total += 1
            volume += size
            txs += len(ids)
            empty += not ids
            start = offset + skip
            body = data[start + length:offset + size]
            events.extend(registrations(body, slot))
            if not full:
                continue
            issuers.update(blake2b(header[3], digest_size=28).digest() + election.h(header[4]))
            tx, paths = other.transactions(ids)
            require(tx == trie(ids), f"transaction root at {slot}")
            root = other.commitment(MAGIC, slot, epoch, tx, state)
            require(root == election.combine(MAGIC, slot, epoch, tx, state), "v2 digest")
            proofs(ids, paths, (MAGIC, slot, epoch, root), state, counts)
            raw = data[start:start + length]
            _, signature = cbor2.loads(raw)
            require(cbor2.dumps([header, signature]) == raw, "header round trip")
            require(len(cbor2.dumps([header + [root], signature])) == length + 34, "header width")
            sizes[length] += 1
            chain.update(root)
            legacy.update(other.word(slot) + combine(MAGIC, slot, epoch, tx, stake))
            order.update(RECORD.pack(slot, epoch, len(ids)))
    require(total > 0, "empty epoch")
    result = dict(epoch=epoch, first=first, last=last, firstSlot=first_slot, lastSlot=last_slot,
                  ancestor=ancestor, tip=previous.hex(), blocks=total, transactions=txs,
                  blockBytes=volume, empty=empty, registrations=events)
    if full:
        result.update(rootSequenceSha256=chain.hexdigest(), legacySha256=legacy.hexdigest(),
                      issuerSha256=issuers.hexdigest(), orderSha256=order.hexdigest(),
                      proofBytes=sorted([i, n] for i, n in counts.items()),
                      headerBytes=sorted([i, n] for i, n in sizes.items()))
    return result


def replay(inputs, jobs, folder=None):
    require(set(inputs) == set(range(FIRST - 2, END)), "expected 32 epochs including warm-up")
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        tasks = [pool.submit(scan, e, row, folder) for e, row in inputs.items()]
        for task in as_completed(tasks):
            yield task.result()
