"""Check archived historical block results or repeat every transaction proof from original bytes."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

from archive import CHUNK, END, FIRST, first_chunk
from replay_mainnet import INITIAL, START as PREDECESSOR
from v2_blocks import replay
from v2_history import DATA, ROOT, START, history, require


def settings(inputs, reference, records):
    paths = (ROOT / "readiness/inputs.sha256").read_text().splitlines()
    pins = {name: bytes.fromhex(h) for h, name in (line.split() for line in paths)}
    batches = {e: dict(chunks=h) for e, h in zip(range(START, FIRST), inputs["warmup"], strict=True)}
    for r in records:
        e = r["epoch"]
        numbers = range(first_chunk(e), first_chunk(e + 1))
        batch = sha256(b"".join(pins[f"downloads/{n:05}.tar.zst"] for n in numbers))
        batches[e] = dict(chunks=batch.hexdigest(), current=r["current"], forecast=r["forecast"],
                          stakeRoot=reference[e]["stakeRoot"])
    return batches


def fingerprint(events):
    return sha256(json.dumps(events, separators=(",", ":")).encode()).hexdigest()


def check_bins(counts, entries, total):
    require([n for n, _ in entries] == sorted({n for n, _ in entries})
            and all(type(n) is int and n > 0 and type(k) is int and k > 0 for n, k in entries)
            and sum(k for _, k in entries) == total, "incomplete size distribution")
    counts.update(dict(entries))


def describe(counts):
    def rank(p):
        threshold = (sum(counts.values()) * p + 99) // 100
        for width, count in sorted(counts.items()):
            threshold -= count
            if threshold <= 0:
                return width

    return dict(count=sum(counts.values()), bytes=sum(w * n for w, n in counts.items()),
                minimum=min(counts), median=rank(50), p99=rank(99), maximum=max(counts))


def audit(inputs, reference, records, rows):
    require([r["epoch"] for r in rows] == list(range(START, END)), "missing or repeated epoch")
    previous = None
    headers, proofs = Counter(), Counter()
    empty = 0
    for row in rows:
        e = row["epoch"]
        lo, hi = (first_chunk(t) * CHUNK for t in (e, e + 1))
        events = [x for x in inputs["registrations"] if lo <= x[0] < hi]
        require(row["registrationSha256"] == fingerprint(events), f"registration stream at {e}")
        require(row["last"] - row["first"] + 1 == row["blocks"] > 0
                and lo <= row["firstSlot"] <= row["lastSlot"] < hi, "inconsistent block range")
        if previous:
            require(row["ancestor"] == previous["tip"] and row["first"] == previous["last"] + 1,
                    "unlinked epochs")
        previous = row
        if e == FIRST - 1:
            require((row["tip"], row["lastSlot"]) == (INITIAL, PREDECESSOR), "wrong predecessor")
        if e < FIRST:
            continue
        for field in ("blocks", "transactions", "blockBytes", "tip", "firstSlot", "lastSlot"):
            require(str(row[field]) == reference[e][field], f"changed {field} at epoch {e}")
        require(row["legacySha256"] == reference[e]["sequenceSha256"], "legacy root sequence")
        require(row["issuerSha256"] == records[e - FIRST]["issuerSha256"], "wrong issuer pair")
        for field in ("orderSha256", "rootSequenceSha256"):
            require(len(bytes.fromhex(row[field])) == 32, "wrong digest length")
        check_bins(headers, row["headerBytes"], row["blocks"])
        check_bins(proofs, row["proofBytes"], row["transactions"])
        require(0 <= row["empty"] <= row["blocks"], "empty block count")
        empty += row["empty"]
    return dict(headers=describe(headers), proofs=describe(proofs), emptyBlocks=empty,
                additionalBytes=sum(headers.values()) * 34)


def reproduce(batches, jobs, downloads):
    rows = []
    for row in replay(batches, jobs, downloads):
        row["registrationSha256"] = fingerprint(row.pop("registrations"))
        rows.append(row)
        print("Scanned", row["epoch"], flush=True)
    return sorted(rows, key=lambda r: r["epoch"])


if __name__ == "__main__":
    from v2_profile import verify as verify_profile

    cli = argparse.ArgumentParser(description=__doc__)
    source = cli.add_mutually_exclusive_group()
    source.add_argument("--fetch", action="store_true", help="use temporary files per epoch")
    source.add_argument("--downloads", type=Path, help="persistent cache, fetch missing archives")
    cli.add_argument("--jobs", type=int, default=3)
    args = cli.parse_args()
    data, refs, tables = history()
    batches = settings(data, refs, tables)
    saved = json.loads((DATA / "blocks.json").read_bytes())
    summary = audit(data, refs, tables, saved)
    verify_profile(saved, json.loads((DATA / "profile.json").read_bytes()))
    if args.fetch or args.downloads:
        if args.downloads:
            args.downloads.mkdir(exist_ok=True, parents=True)
        measured = reproduce(batches, args.jobs, args.downloads)
        require(audit(data, refs, tables, measured) == summary and measured == saved,
                "block scan differs from archive")
        print("Recomputed both transaction tries and checked every proof and altered ID.")
    else:
        print("Checked archived transcripts and counts. Use --fetch to repeat the block scan.")
    print(json.dumps(summary, indent=2))
