"""Check Conway blocks using their original bytes and the immutable secondary index."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import struct
import sys
import tarfile
import zlib

import cbor2
import zstandard

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from pair_input import h, trie  # noqa: E402
from transactions import transactions  # noqa: E402

FIRST, END = 640, 670
SLOTS = 432000
CHUNK = 21600
INDEX = struct.Struct(">QHHI32sQ")
RECORD = struct.Struct(">QQI")


def first_chunk(epoch):
    return 208 + 20 * (epoch - 208)


def unpack(path, number):
    names = {f"immutable/{number:05}.{suffix}" for suffix in ("chunk", "primary", "secondary")}
    files = {}
    with zstandard.open(path) as stream, tarfile.open(fileobj=stream, mode="r|") as tar:
        for entry in tar:
            if entry.name not in names or not entry.isfile() or entry.size > 256 << 20:
                raise ValueError(f"unexpected archive member in {path}")
            names.remove(entry.name)
            files[entry.name.split(".")[-1]] = tar.extractfile(entry).read()
    if names:
        raise ValueError(f"missing entries in {path}")
    return files


def decode(data, offset, skip, length, end, *, fields=10):
    if skip != 3 or data[offset : offset + skip] != b"\x82\x07\x85":
        raise ValueError("expected a Conway block")
    pos = offset + skip + length
    raw = data[offset + skip : pos]
    header, _ = cbor2.loads(raw)
    if len(header) != fields or header[6] != end - pos:
        raise ValueError("invalid header or body size")
    body = data[pos:end]
    # The Praos body digest binds four separately encoded CBOR terms.
    stream = BytesIO(body)
    hashes = []
    for _ in range(4):
        start = stream.tell()
        cbor2.load(stream)
        hashes.append(h(body[start : stream.tell()]))
    if stream.tell() != len(body) or h(b"".join(hashes)) != header[7]:
        raise ValueError("body hash mismatch")
    return header, h(raw), transactions(body, 0)


def blocks(data, secondary, number):
    records = list(INDEX.iter_unpack(secondary))
    if not records or records[0][0] != 0:
        raise ValueError("missing initial block")
    for i, (offset, skip, length, crc, key, slot) in enumerate(records):
        end = records[i + 1][0] if i + 1 < len(records) else len(data)
        if not offset < end <= len(data) or zlib.crc32(data[offset:end]) != crc:
            raise ValueError(f"invalid indexed block at {slot}")
        header, digest, ids = decode(data, offset, skip, length, end)
        if digest != key or header[1] != slot or slot // CHUNK != number:
            raise ValueError(f"index disagrees with block at {slot}")
        yield header, digest, ids, end - offset


def scan(work, epoch, keep_from=None):
    dest = work / "trace" / str(epoch)
    dest.mkdir(parents=True, exist_ok=True)
    prev = None
    last = last_slot = -1
    sizes, txs, checksums = [], [], {}
    with (
        (dest / "blocks.bin").open("wb") as events,
        (dest / "roots.bin").open("wb") as roots,
    ):
        for n in range(first_chunk(epoch), first_chunk(epoch + 1)):
            path = work / "downloads" / f"{n:05}.tar.zst"
            checksums[path.name] = sha256(path.read_bytes()).hexdigest()
            files = unpack(path, n)
            if keep_from is not None and n >= keep_from:
                immutable = work / "full/db/immutable"
                immutable.mkdir(exist_ok=True, parents=True)
                for suffix, contents in files.items():
                    target = immutable / f"{n:05}.{suffix}"
                    if not target.exists():
                        target.write_bytes(contents)
                    elif target.read_bytes() != contents:
                        raise ValueError(f"existing chunk differs at {target}")
            for header, digest, ids, width in blocks(files["chunk"], files["secondary"], n):
                height, slot, parent = header[:3]
                if prev is None:
                    first, start_slot, ancestor = height, slot, parent.hex()
                elif parent != prev or height != last + 1 or slot <= last_slot:
                    raise ValueError(f"chain discontinuity at {slot}")
                prev, last, last_slot = digest, height, slot
                events.write(RECORD.pack(slot, epoch, len(ids)) + b"".join(ids))
                roots.write(trie(ids))
                sizes.append(width)
                txs.append(len(ids))
    (info,) = json.loads((work / "epoch" / f"{epoch}.json").read_text())
    if (info["epoch_no"], info["blk_count"], info["tx_count"]) != (
        epoch,
        len(sizes),
        sum(txs),
    ):
        raise ValueError(f"independent count mismatch in {epoch}: {len(txs)}, {sum(txs)}")
    record = dict(
        epoch=epoch,
        first=first,
        last=last,
        firstSlot=start_slot,
        lastSlot=last_slot,
        ancestor=ancestor,
        tip=prev.hex(),
        blocks=len(txs),
        transactions=sum(txs),
        blockBytes=sum(sizes),
        histogram=sorted(Counter(txs).items()),
        activeStake=int(info["active_stake"]),
        files=checksums,
    )
    (dest / "audit.json").write_text(json.dumps(record, indent=2) + "\n")
    return record


def audit(work, first, end):
    records = []
    for epoch in range(first, end):
        entry = json.loads((work / "trace" / str(epoch) / "audit.json").read_text())
        if entry["epoch"] != epoch or entry["blocks"] != entry["last"] - entry["first"] + 1:
            raise ValueError("unexpected audit entry")
        if records and (
            entry["ancestor"] != records[-1]["tip"] or entry["first"] != records[-1]["last"] + 1
        ):
            raise ValueError(f"chain discontinuity at {epoch}")
        records.append(entry)
    return records


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("work", type=Path)
    cli.add_argument("--first", type=int, default=FIRST)
    cli.add_argument("--end", type=int, default=END, help="exclusive")
    cli.add_argument("--jobs", type=int, default=3)
    cli.add_argument("--keep-from", type=int, help="also unpack immutable files for ledger replay")
    args = cli.parse_args()
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        tasks = [
            pool.submit(scan, args.work, e, args.keep_from) for e in range(args.first, args.end)
        ]
        for task in tasks:
            row = task.result()
            print(row["epoch"], row["blocks"], row["transactions"], flush=True)
    records = audit(args.work, args.first, args.end)
    print(len(records), "epochs", sum(x["blocks"] for x in records), "blocks")
