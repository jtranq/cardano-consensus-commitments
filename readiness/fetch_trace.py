"""Reassemble BlockFetch on a private, single-source Conway catch-up connection."""

from bisect import bisect_left
from io import BytesIO
from pathlib import Path
from struct import Struct

import cbor2

from measure import h
from phases import events, intervals

MUX = Struct("!IHH")
FETCH = 3


def messages(parts, protocol, origin):
    # A socket write can contain a partial MUX header, several segments or
    # just part of a CBOR message. Timestamp the write carrying the last byte.
    wire = b"".join(payload for _, payload in parts)
    ends, stamps, cursor = [], [], 0
    for stamp, payload in parts:
        cursor += len(payload)
        ends.append(cursor)
        stamps.append(round((stamp - origin) / 1000))
    if stamps != sorted(stamps) or (stamps and stamps[0] < 0):
        raise ValueError("receiver clock moved backwards")
    cursor = 0
    body = bytearray()
    offsets, times = [], []
    while cursor < len(wire):
        if len(wire) - cursor < MUX.size:
            raise ValueError("truncated MUX header")
        _, number, size = MUX.unpack_from(wire, cursor)
        cursor += MUX.size
        end = cursor + size
        if end > len(wire):
            raise ValueError("truncated MUX segment")
        if number == protocol:
            body.extend(wire[cursor:end])
            offsets.append(len(body))
            times.append(stamps[bisect_left(ends, end)])
        cursor = end
    stream = BytesIO(body)
    while stream.tell() < len(body):
        message = cbor2.load(stream)
        yield times[bisect_left(offsets, stream.tell())], message


def point(value, index):
    slot, digest = value
    if not isinstance(slot, int) or digest not in index:
        raise ValueError("unknown request point")
    return index[digest]


def parse(chunks, keys, origin):
    index = {bytes.fromhex(k): i for i, k in enumerate(keys)}
    if len(index) != len(keys):
        raise ValueError("duplicate signed header")
    batches = []
    for request, message in messages(chunks[0], FETCH, origin):
        if message == [1]:
            continue
        tag, start, stop = message
        a, b = point(start, index), point(stop, index)
        if tag != 0 or a > b or a != (batches[-1][1] + 1 if batches else 0):
            raise ValueError("unexpected request range")
        batches.append([a, b, request])
    arrivals = []
    count = 0
    for when, message in messages(chunks[1], FETCH | 0x8000, origin):
        if count >= len(batches):
            raise ValueError("unsolicited response")
        batch = batches[count]
        if message == [2] and len(batch) == 3:
            batch.append(when)
        elif message == [5] and len(batch) == 4 and len(arrivals) == batch[1] + 1:
            batch.append(when)
            count += 1
        elif len(message) == 2 and message[0] == 4 and len(batch) == 4:
            block = message[1]
            if not isinstance(block, cbor2.CBORTag) or block.tag != 24:
                raise ValueError("expected a serialized block")
            stream = BytesIO(block.value)
            if stream.read(3) != b"\x82\x07\x85":
                raise ValueError("wrong Conway envelope")
            cbor2.load(stream)
            digest = h(block.value[3 : stream.tell()])
            if index.get(digest) != len(arrivals) or len(arrivals) > batch[1]:
                raise ValueError("unexpected signed header")
            arrivals.append(when)
        else:
            raise ValueError("unexpected BlockFetch message")
    if count != len(batches) or len(arrivals) != len(keys):
        raise ValueError("incomplete fetch")
    return dict(batches=batches, arrivals=arrivals)


def pauses(path: Path, origin):
    clock = []
    spans = list(intervals(events(path.read_bytes(), wall_clock=clock)))
    (offset,) = clock
    merged = []
    for name, _, start, end in sorted(spans, key=lambda row: row[2]):
        if name != "gc":
            continue
        a, b = (round((offset + t - origin) / 1000) for t in (start, end))
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    if not merged:
        raise ValueError("no GC events")
    return merged
