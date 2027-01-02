"""Exercise signed Babbage, Conway and Dijkstra blocks on an isolated test network."""

import argparse
from contextlib import ExitStack
from hashlib import blake2b, sha256
from io import BytesIO
import gzip
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import cbor2

from election_trial import MAGIC, require
from cluster import (PAYMENT, configure, generate, node, ports, prepare_payments,
                     query, read, submit, wait_for, write)
from scenarios import find_event
from election import combine, consensus, h
from pair_input import trie
from praos_crypto import ed25519, kes, u64
from check_independent import pools, tx_cases
from linux_trial import digest
from sites_report import initial_weights
from transactions import transactions
from v2_capacity import CLI_SHA256, NODE_SHA256
from v2_network import distribution, entries

K = 12
EPOCH = 20 * K
SLOT_MS = 70
KES_SLOTS = 10000
KES_EVOLUTIONS = 60
ERAS = ("Babbage", "Conway", "Dijkstra", "Dijkstra")
TAGS = (6, 7, 8, 8)
FAULTS = ("early", "missing", "incorrect")


def setup(cli, base, folder):
    generate(cli, base, magic=MAGIC)
    configure(base, folder, MAGIC, k=K, slot=SLOT_MS / 1000, major=8)
    config = read(folder / "config.json")
    config.update(TestConwayHardForkAtEpoch=1, TestDijkstraHardForkAtEpoch=2)
    config["LedgerDB"]["Snapshots"]["SnapshotInterval"] = 2
    write(folder / "config.json", config)
    return read(folder / "shelley-genesis.json")


def point(cli, log, minimum):
    def reached():
        t = query(cli, log, MAGIC, "tip")
        if t.get("block") is not None and t["slot"] >= minimum:
            return {k: t[k] for k in ("block", "slot", "hash", "epoch", "era")}
    return wait_for(reached, 55, "tip at " + str(minimum), interval=0.25)


def snapshot(cli, log):
    return query(cli, log, MAGIC, "stake-snapshot", "--all-stake-pools")


def blocks(folder, role, count):
    db = folder / role / "db"
    found = {}
    for path in [*sorted((db / "immutable").glob("*.chunk")),
                 *sorted((db / "volatile").glob("blocks-*.dat"))]:
        raw = path.read_bytes()
        stream = BytesIO(raw)
        while stream.tell() < len(raw):
            start = stream.tell()
            _, block = cbor2.load(stream)
            height = block[0][0][0]
            if height < count:
                encoded = raw[start:stream.tell()]
                require(found.setdefault(height, encoded) == encoded, "unexpected competing block")
    require(set(found) == set(range(count)), "incomplete prefix")
    return [found[i] for i in range(count)]


def positive(binary, cli, work, stock, *, relay_binary=None):
    relay_binary = relay_binary or binary
    base, root = work / "keys", work / "network"
    genesis = setup(cli, base, root)
    (payment, txid), (additional, second) = prepare_payments(cli, base, 2, dijkstra_from=1)
    p, r, old = ports(3)
    record = dict(genesis=genesis, payment=txid, additional=second, views=[], tips=[])

    def sample(producer, epoch):
        tip = point(cli, producer, epoch * EPOCH + 14)
        print("Selected", tip, flush=True)
        require((tip["epoch"], tip["era"]) == (epoch, ERAS[epoch]), "wrong era")
        record["tips"].append(tip)
        record["views"].append(snapshot(cli, producer) if epoch else None)

    with ExitStack() as stack:
        producer = stack.enter_context(node(binary, base, root, "producer", p, [], 1, ipc=True))
        if stock:
            legacy = stack.enter_context(node(stock, base, root, "legacy", old, [p], ipc=True))
        with node(relay_binary, base, root, "relay", r, [p], ipc=True) as relay:
            sample(producer, 0)
            wait_for(lambda: find_event(relay, "TookSnapshot"), 12, "Babbage snapshot")
            record["stopped"] = point(cli, relay, 36)
            if stock:
                record["legacyBefore"] = point(cli, legacy, 24)
        sample(producer, 1)
        submit(cli, producer, MAGIC, payment)
        with node(relay_binary, base, root, "relay", r, [p], ipc=True) as relay:
            record["restored"] = wait_for(lambda: find_event(relay, "ReplayFromSnapshot"),
                                           12, "Babbage restore")
            record["resumed"] = point(cli, relay, EPOCH + 24)
            sample(producer, 2)
            submit(cli, producer, MAGIC, additional, era="dijkstra")
            sample(producer, 3)
            record["end"] = point(cli, relay, record["tips"][-1]["slot"])
            record["finalView"] = snapshot(cli, relay)
            if stock:
                record["legacyAfter"] = point(cli, legacy, 24)
    for log in (producer, relay):
        require(not find_event(log, "InvalidBlock"), "unexpected activation rejection")
    limit = record["end"]["block"] + 1
    record.update(chain=blocks(root, "producer", limit), received=blocks(root, "relay", limit))
    if stock:
        record["legacy"] = blocks(root, "legacy", record["legacyAfter"]["block"] + 1)
    return record


def negative(binary, peer, cli, work, fault):
    base, root = work / "keys", work / "network"
    genesis = setup(cli, base, root)
    p, r = ports(2)
    with node(binary, base, root, "relay", r, [p], ipc=True) as relay, node(
            peer, base, root, "producer", p, [], 1, ipc=True) as producer:
        if fault != "early":
            point(cli, relay, 24)
        rejection = wait_for(lambda: find_event(relay, "InvalidBlock"), 55,
                             "first rejected " + fault, interval=0.25)
        point(cli, producer, (0 if fault == "early" else EPOCH) + 32)
        view = None if fault == "early" else snapshot(cli, producer)
        tip = query(cli, relay, MAGIC, "tip")
        end = point(cli, producer, 0)
    accepted = tip["block"] + 1 if tip.get("block") is not None else 0
    chain = blocks(root, "producer", end["block"]+1)
    print("Rejected", fault, "after", accepted, "blocks", flush=True)
    return dict(genesis=genesis, chain=chain, view=view, accepted=accepted,
                received=blocks(root, "relay", accepted), tip=tip.get("hash"),
                rejected=rejection["block"]["hash"], error=str(rejection["error"]))


def run(binary, cli, stock=None):
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        try:
            record = positive(binary, cli, work, stock)
            if stock:
                record["faults"] = {}
                for label, peer in zip(FAULTS, (binary.with_name("early"), stock,
                                                binary.with_name("incompatible")), strict=True):
                    place = work / label
                    place.mkdir()
                    record["faults"][label] = negative(binary, peer, cli, place, label)
            return record
        except Exception:
            for path in work.glob("**/network/*/stderr"):
                print(path.parent.name, path.read_text()[:550], flush=True)
            raise


def decode(raw, epoch, extended):
    """Strict reader for these private fixtures. The slot schedule chooses the layout."""
    tag = TAGS[epoch]
    require(raw[:3] == bytes((130, tag, 130 if tag == 8 else 133)), "wrong era or block layout")
    stream = BytesIO(raw)
    stream.seek(3)
    header, signature = cbor2.load(stream)
    encoded = raw[3:stream.tell()]
    require(len(header) == (11 if extended else 10) and len(signature) == 448
            and encoded == cbor2.dumps([header, signature]), "wrong signed header layout")
    require(header[1] // EPOCH == epoch, "slot outside expected epoch")
    if extended:
        require(type(header[10]) is bytes and len(header[10]) == 32
                and len(encoded) == len(cbor2.dumps([header[:10], signature])) + 34,
                "wrong commitment encoding")
    hot, counter, start, certificate = header[8]
    require(all(type(v) is bytes for v in (header[3], hot, certificate, signature))
            and len(hot) == 32 and all(type(v) is int and 0 <= v < 2**64
                                       for v in (counter, start, header[1])), "wrong certificate")
    period = header[1] // KES_SLOTS - start
    require(0 <= period < KES_EVOLUTIONS, "expired certificate")
    ed25519(header[3], certificate, hot + u64(counter) + u64(start), "OCert signature")
    kes(hot, period, signature, cbor2.dumps(header))
    body = raw[stream.tell():]
    require(header[6] == len(body), "wrong body size")
    if tag == 8:
        # One memoized body. The fixture has zero or one ordinary payment,
        # no auxiliary data and neither a Leios nor a Peras certificate.
        require(stream.read(2) in (b"\x83\x80", b"\x83\x81"), "unexpected Dijkstra body")
        ids = []
        if body[1] == 0x81:
            require(stream.read(1) == b"\x84", "expected an in-block transaction")
            start = stream.tell()
            cbor2.load(stream)
            ids.append(h(raw[start:stream.tell()]))
            witnesses = cbor2.load(stream)
            require(isinstance(witnesses, dict) and stream.read(2) == b"\xf6\xf5",
                    "unexpected Dijkstra transaction")
        require(stream.read(2) == b"\xf6\xf6", "unexpected Dijkstra certificates")
        digest_body = h(body)
    else:
        pieces, values = [], []
        for _ in range(4):
            start = stream.tell()
            values.append(cbor2.load(stream))
            pieces.append(h(raw[start:stream.tell()]))
        digest_body = h(b"".join(pieces))
        ids = transactions(body, 0)
        require(not values[3] and len(values[0]) == len(values[1]) == len(ids), "wrong transactions")
    require(stream.tell() == len(raw) and header[7] == digest_body, "wrong block body digest")
    return header, h(encoded), ids


def check_genesis(genesis):
    require(genesis["networkMagic"] == MAGIC and genesis["securityParam"] == K
            and genesis["epochLength"] == EPOCH and genesis["slotLength"] == SLOT_MS / 1000
            and genesis["maxKESEvolutions"] == KES_EVOLUTIONS
            and genesis["slotsPerKESPeriod"] == KES_SLOTS
            and genesis["protocolParams"]["protocolVersion"]["major"] == 8,
            "wrong starting era fixture")
    pools = genesis["extraConfig"]["stakePools"]["data"]
    amounts = initial_weights(genesis)
    require(len(amounts) == len(pools) == 1 and min(amounts.values()) > 0, "wrong pool set")
    rows = dict(pools={p.hex():dict(stakeSet=v, stakeMark=v) for p,v in amounts.items()},
                total=dict(stakeSet=sum(amounts.values()), stakeMark=sum(amounts.values())))
    return pools, rows


def check_point(tip, rows, epoch):
    i = tip["block"]
    require(type(i) is int and 0 <= i < len(rows), "wrong point height")
    header, key, _ = rows[i]
    require(tip == dict(block=i, hash=key.hex(), slot=header[1], era=ERAS[epoch], epoch=epoch)
            and header[1] // EPOCH == epoch, "point outside selected chain")


def ordered(chain, registrations, signed, fault=None):
    rows = []
    counters = {}
    parent, last = None, -1
    for height, raw in enumerate(chain):
        # Read the candidate slot before examining its era tag or extension.
        stream = BytesIO(raw)
        stream.seek(3)
        slot = cbor2.load(stream)[0][1]
        epoch = slot // EPOCH
        require(0 <= epoch < len(ERAS), "slot outside fixture")
        extended = signed and (epoch > 0 or fault == "early")
        header, key, ids = decode(raw, epoch, extended)
        require((header[0], header[2]) == (height, parent) and slot > last, "disconnected chain")
        pool = blake2b(header[3], digest_size=28).hexdigest()
        require(pool in registrations and registrations[pool]["vrf"] == h(header[4]).hex(),
                "wrong issuer keys")
        previous = counters.get(pool, 0)
        require(previous <= header[8][1] <= (previous + 1) % 2**64, "OCert counter")
        counters[pool] = header[8][1]
        parent, last = key, slot
        rows.append((header, key, ids))
    return rows


def validate_restore(record, rows):
    import re

    for tip, epoch in zip(record["tips"], range(4), strict=True):
        check_point(tip, rows, epoch)
    for field, e in (("stopped", 0), ("resumed", 1), ("end", 3)):
        check_point(record[field], rows, e)
    require(record["end"]["block"] + 1 == len(rows), "wrong final tip")
    restored = record["restored"]
    match = re.fullmatch(r"ReplayStart \(Point \(At \(Block \{blockPointSlot = SlotNo (\d+), "
                         r"blockPointHash = ([0-9a-f]{64})\}\)\)\)", restored["tip"])
    require(restored["kind"] == "ReplayFromSnapshot" and match, "missing snapshot restore")
    slot = int(match[1])
    require(slot < EPOCH and restored["snapshot"]["snapshot"] ==
            f"DiskSnapshot {{dsNumber = {slot}, dsSuffix = Nothing}}"
            and any(b[1] == slot and k.hex() == match[2] for b, k, _ in rows
                    if b[0] <= record["stopped"]["block"]), "snapshot outside Babbage prefix")
    return slot


def payment(record, rows):
    spent = [(i, ids) for i, (_, _, ids) in enumerate(rows) if ids]
    require(len(spent) == 2, "expected Conway and Dijkstra payments")
    (i, txs), (j, second) = spent
    require(rows[i][0][1] // EPOCH == 1 and txs == [bytes.fromhex(record["payment"])],
            "wrong payment block")
    tx, = cbor2.loads(record["chain"][i])[1][1]
    wallet, delegated = tx[1]
    extra = record["genesis"]["extraConfig"]
    require(set(tx) == {0, 1, 2} and len(wallet[0]) == 29 and wallet[0][0] == 0x60
            and set(tx[0]) == {(h(wallet[0]), 0)}
            and extra["initialFunds"]["data"][wallet[0].hex()] == wallet[1] + PAYMENT + tx[2]
            and len(delegated[0]) == 57 and delegated[0][0] == 0 and delegated[1] == PAYMENT
            and extra["stakeCredentials"]["data"][delegated[0][-28:].hex()]
            in extra["stakePools"]["data"], "unexpected payment")
    require(rows[j][0][1] // EPOCH == 2 and second == [bytes.fromhex(record["additional"])],
            "wrong Dijkstra payment")
    next_tx = cbor2.loads(record["chain"][j])[1][1][0][0][0]
    change, deposit = next_tx[1]
    require(set(next_tx) == {0, 1, 2} and set(next_tx[0]) == {(txs[0], 0)}
            and change[0] == wallet[0] and deposit == delegated
            and change[1] + deposit[1] + next_tx[2] == wallet[1], "wrong cross-era spend")
    return i, j


def check_valid(record, signed):
    reg, initial = check_genesis(record["genesis"])
    require(record["chain"] == record["received"], "different selected histories")
    rows = ordered(record["chain"], reg, signed)
    restored = validate_restore(record, rows)
    index, successor = payment(record, rows)
    views = record["views"]
    require(len(views) == 4 and views[0] is None and views[3] == record["finalView"],
            "missing ledger views or divergent relay")
    current = distribution(initial, "stakeSet", reg)
    roots = [current, current]
    for view in views[1:]:
        require(distribution(view, "stakeSet", reg) == roots[-1], "forecast did not promote")
        roots.append(distribution(view, "stakeMark", reg))
    require(roots[2] == current and roots[3] != current, "missing stake change")
    transcript = sha256()
    boundaries = []
    for body, key, ids in rows:
        height, slot = body[:2]
        e = slot // EPOCH
        if e == len(boundaries):
            boundaries.append(dict(era=ERAS[e], height=height, slot=slot, hash=key.hex(),
                                   version=body[9], fields=len(body), blocks=0))
        require(e == len(boundaries)-1, "missing boundary")
        boundaries[e]["blocks"] += 1
        if e == 0:
            continue
        state = consensus(e, roots[e], roots[e+1])
        tx = trie(ids)
        expected = combine(MAGIC, slot, e, tx, state)
        if signed:
            require(body[10] == expected, "wrong active commitment")
        context = MAGIC, slot, e, expected
        if ids:
            tx_cases(ids, context=context, state=state)
        if boundaries[e]["blocks"] == 1:
            tables = [entries(views[e], f, reg) for f in ("stakeSet", "stakeMark")]
            boundaries[e]["proofs"] = pools(tables, context, tx)
        transcript.update(expected)
    require(len(boundaries) == 4, "incomplete transition")
    result = dict(epochs=boundaries, blocks=len(rows), restoredSlot=restored, paymentHeight=index,
                  successorHeight=successor, payments=[record["payment"], record["additional"]],
                  tip=record["end"]["hash"], roots=[root.hex() for root in roots[1:]],
                  stakeChange=views[3]["total"]["stakeSet"]-views[1]["total"]["stakeSet"])
    if signed:
        for key in ("legacyBefore", "legacyAfter"):
            check_point(record[key], rows, 0)
        length = len(record["legacy"])
        require(0 < record["legacyBefore"]["block"]+1 <= length == record["legacyAfter"]["block"]+1
                and record["legacy"] == record["chain"][:length], "legacy node crossed activation")
        result.update(legacyBlocks=length, signedSha256=transcript.hexdigest())
    else:
        result.update(hypotheticalSha256=transcript.hexdigest())
    return result


def check_rejection(record, fault):
    reg, initial = check_genesis(record["genesis"])
    rows = ordered(record["chain"], reg, fault != "missing", fault)
    boundary = 0 if fault == "early" else EPOCH
    index = next((i for i, (b, _, _) in enumerate(rows) if b[1] >= boundary), None)
    require(index is not None and index+1 < len(rows) and (index == 0) == (fault == "early")
            and not any(ids for _, _, ids in rows), "wrong rejection branch")
    header, key, _ = rows[index]
    epoch = boundary // EPOCH
    require(header[1] // EPOCH == epoch and record["accepted"] == index
            and record["received"] == record["chain"][:index]
            and record["tip"] == (rows[index-1][1].hex() if index else None)
            and record["rejected"] == key.hex(), "wrong rejected block or adoption")
    current = distribution(initial, "stakeSet", reg)
    if epoch:
        view = record["view"]
        require(current == distribution(view, "stakeSet", reg), "wrong active distribution")
        future = distribution(view, "stakeMark", reg)
    else:
        future = current

    def root(forecast):
        return combine(MAGIC, header[1], epoch, trie([]), consensus(epoch, current, forecast))

    expected = root(future) if epoch else None
    supplied = header[10] if len(header) == 11 else None
    require(supplied != expected and (fault == "missing" or
            supplied == root(h(future) if fault == "incorrect" else future)), "wrong negative fixture")
    error = record["error"]
    require("InvalidCommitment" in error and ("Nothing" in error) == (fault != "incorrect")
            and all(value.hex() in error for value in (expected, supplied) if value is not None),
            "wrong rejection reason")
    return dict(fault=fault, accepted=index, rejected=key.hex(), slot=header[1],
                expected=expected.hex() if expected else None, supplied=supplied.hex() if supplied else None)


def tools(binary, cli, stock):
    require(digest(cli) == CLI_SHA256, "wrong CLI")
    result = dict(cli=CLI_SHA256, binary=digest(binary))
    if stock:
        require(digest(stock) == NODE_SHA256, "wrong stock binary")
        result.update(stock=NODE_SHA256, plan=digest(binary.with_name("honest.plan.json")),
                      early=digest(binary.with_name("early")),
                      incorrect=digest(binary.with_name("incompatible")))
        require(len({result[k] for k in ("binary", "stock", "early", "incorrect")}) == 4,
                "identical tool identities")
    else:
        require(result["binary"] == NODE_SHA256, "expected pinned upstream")
    return result


def report(folder, suite=None):
    raw = (folder / "network.cbor.gz").read_bytes()
    data = cbor2.loads(gzip.decompress(raw))
    ids = data["tools"]
    require(ids["cli"] == CLI_SHA256, "unknown CLI")
    signed = suite is not None
    if signed:
        pinned = read(suite)["tools"]
        require(ids["stock"] == pinned["stock"] == NODE_SHA256 and ids["cli"] == pinned["cli"]
                and ids["incorrect"] == pinned["incompatible"]
                and {k: ids[k] for k in ("binary", "plan")} == pinned["build"]["candidate"]
                and len({ids[k] for k in ("binary", "stock", "early", "incorrect")}) == 4,
                "different suite")
        require(set(data["faults"]) == set(FAULTS), "missing negative case")
    else:
        require(ids == dict(cli=CLI_SHA256, binary=NODE_SHA256) and "faults" not in data,
                "expected the upstream control")
    positive = check_valid(data, signed)
    controls = [check_rejection(data["faults"][f], f) for f in FAULTS] if signed else []
    return dict(signed=signed, tools=ids, positive=positive, controls=controls,
                archive=sha256(raw).hexdigest())


def vectors(folder, result):
    """Small signed examples for offline review after the full trial archive expires."""
    raw = (folder / "network.cbor.gz").read_bytes()
    require(sha256(raw).hexdigest() == result["archive"], "different trial")
    data = cbor2.loads(gzip.decompress(raw))
    positive = result["positive"]
    for epoch, first in enumerate(positive["epochs"]):
        view = data["views"][epoch]
        stake = None if not epoch else [view["total"][k] for k in ("stakeSet", "stakeMark")]
        yield dict(case="first" + str(epoch), stake=stake,
                   block=data["chain"][first["height"]].hex())
    yield dict(case="lastLegacy", block=data["chain"][positive["epochs"][1]["height"]-1].hex())
    yield dict(case="payment", block=data["chain"][positive["paymentHeight"]].hex())
    yield dict(case="successor", block=data["chain"][positive["successorHeight"]].hex())
    for case in result["controls"]:
        name = case["fault"]
        record = data["faults"][name]
        view = record["view"] or check_genesis(record["genesis"])[1]
        yield dict(case=name, stake=[view["total"][k] for k in ("stakeSet", "stakeMark")],
                   block=record["chain"][case["accepted"]].hex())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--run", type=Path, nargs=2, metavar=("NODE", "CLI"))
    parser.add_argument("--stock", type=Path, help="legacy peer for the signed trial")
    parser.add_argument("--suite", type=Path, help="require a v2 validator matching this private suite")
    parser.add_argument("--vectors", action="store_true", help="emit public boundary examples")
    args = parser.parse_args()
    if args.run:
        if bool(args.suite) != bool(args.stock):
            parser.error("signed trials require both --stock and --suite")
        args.output.mkdir(parents=True)
        params = (*(p.resolve() for p in args.run), args.stock.resolve() if args.stock else None)
        ids = tools(*params)
        data = run(*params)
        require(ids == tools(*params), "changed executables")
        raw = gzip.compress(cbor2.dumps(data | dict(tools=ids)), mtime=0)
        (args.output / "network.cbor.gz").write_bytes(raw)
    result = report(args.output, args.suite)
    if args.run:
        write(args.output / "summary.json", result)
    require(read(args.output / "summary.json") == result, "changed activation report")
    print(json.dumps(result, indent=2))
    if args.vectors:
        for item in vectors(args.output, result):
            print("Activation vector " + json.dumps(item, separators=(",", ":")))
    if args.run and args.suite and os.environ.get("GITHUB_ACTIONS") == "true":
        print("::notice title=V2 era activation::" + json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    main()
