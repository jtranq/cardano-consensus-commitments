"""Partition two private producers during script traffic, then validate the winning branch."""

import csv
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from hashlib import blake2b
import time

import cbor2

from candidate_network import MAINNET_OUTPUTS, reject_wrong_answer, sample_outputs, seed_outputs
from cluster import events, generate, node, ports, query, read, wait_for, write
from election_trial import MAGIC, decode_block, ordered, require
from integrated import DATA
from links import link
from linux_trial import digest
from script_workload import TRAFFIC, scripted
from testnet import timings
from v2_capacity import K as BASE_K, audit_chain, drive
from v2_pair import HEAP, LEAD, identity, main
from workload import Submission, network, populate

EPOCH = 20 * BASE_K
K = 1350
SLOT_MS = 20
SHORT_ROWS = 8
RANK = 501
PILOT = dict(outputs=50_000, slot_ms=5, lead=15)


def allocate(seed, weights):
    """Give the second producer a shorter branch within the winner's forecast horizon."""
    details = populate(seed, weights)
    path = seed / "shelley-genesis.json"
    genesis = read(path)
    funds = genesis["extraConfig"]["initialFunds"]["data"]
    second, smaller = [next(a for a in funds if len(a) == 114 and funds[a] == value)
                       for value in (weights[1], weights[RANK-1])]
    funds[second], funds[smaller] = funds[smaller], funds[second]
    write(path, genesis)
    return details


def ancestry(root, role, tip):
    # The volatile DB can include both competing children at a given height.
    blocks = {row[0]: row for row in ordered(root, role)}
    key = tip["hash"]
    chain = []
    for height in range(tip["block"], -1, -1):
        _, body, _, _, raw = blocks[key]
        require(body[0] == height, "missing parent on selected chain")
        chain.append(bytes(raw))
        key = body[2].hex() if body[2] else None
    require(key is None, "wrong origin")
    return chain[::-1]


def trial(binary, cli, work, signed, *, outputs=MAINNET_OUTPUTS, slot_ms=SLOT_MS, lead=LEAD,
          burst=False):
    build = identity(binary, cli, signed)
    seed, root = work / "seed", work / "network"
    weights = read(DATA / "weights.json")
    generate(cli, seed, pools=2, magic=MAGIC)
    details = allocate(seed, weights)
    traffic, probe_count = TRAFFIC, outputs
    if burst:
        import sustained
        rows = sustained.selection(True)[0]
        prepared = sustained.prepare(seed, details, rows)
        probe_count -= sum(row[3] for row in rows)
        traffic = sustained.HISTORY
    network(seed, seed, root, MAGIC, k=K, slot=slot_ms / 1000, start=int(time.time()) + lead)
    template = read(root / "shelley-genesis.json")
    # Widen the forecast horizon without changing the number of slots
    # in the demand schedule. seed_outputs recomputes ShelleyGenesisHash.
    template["epochLength"] = EPOCH
    write(root / "shelley-genesis.json", template)
    genesis = seed_outputs(root, outputs, stream=True)
    inputs = root / "funds.json"
    data = dict(**build, cli=digest(cli), traffic=digest(traffic), genesis=genesis,
                template=template, snapshots={}, fundsBytes=inputs.stat().st_size,
                fundsSha256=digest(inputs))
    p, r = ports(2)
    usage, first = {}, {}

    def launch(role, port, peers, stats, pool=None):
        return node(binary, seed, root, role, port, peers, pool, ipc=True, usage=stats,
                    heap_mib=HEAP, startup_timeout=1200, shutdown_timeout=300)

    def tip(log):
        t = query(cli, log, MAGIC, "tip")
        return {k: t.get(k) for k in ("hash", "slot", "block")}

    def stake(log):
        return query(cli, log, MAGIC, "stake-snapshot", "--all-stake-pools")

    def probe(log):
        return sample_outputs(cli, log, probe_count, weights, magic=MAGIC)

    def switches(log):
        return sum(e["data"].get("kind") == "TraceAddBlockEvent.SwitchedToAFork"
                   for e in events(log))

    def compete():
        source, _, balance = details
        model = query(cli, short, MAGIC, "protocol-parameters")["costModels"]["PlutusV2"]
        schedule, bad = scripted(seed, (source, source, balance), model, SHORT_ROWS)
        transactions = [t for row in schedule for t in row]
        with closing(Submission(short.parent / "node.socket", MAGIC, timeout=120)) as conn:
            for i, tx in enumerate(transactions):
                if i == 1:
                    data["shortRejection"] = reject_wrong_answer(conn, bad)
                conn.submit(tx.tx)
        data["shortIds"] = [t.txid for t in transactions]
        last = None

        def crossed():
            nonlocal last
            point = tip(short)
            if point != last:
                print("Competing height", point["block"], "slot", point["slot"], flush=True)
                last = point
            return (point["slot"] or 0) >= 2 * EPOCH

        wait_for(crossed, 3 * EPOCH * slot_ms / 1000 + 60,
                 "competing pool did not cross two epochs", interval=1)
        data["losingView"] = stake(short)
        peer.close()
        key, body, *_ = ordered(root, "peer")[-1]
        discard = dict(hash=key, slot=body[1], block=body[0])
        data["discard"] = discard
        data["discarded"] = ancestry(root, "peer", discard)
        data["beforeRejoin"] = tip(producer)
        print("Discarded tip and producer", discard, data["beforeRejoin"], flush=True)
        prior = switches(short)
        resumed = peer.enter_context(launch("peer", r, [reconnect], usage))
        data["opened"] = tip(producer)
        print("Reopened", data["opened"], flush=True)
        wait_for(lambda: switches(resumed) > prior, 450,
                 "no fork switch", interval=1)
        data["switched"] = tip(resumed)
        print("Switched", data["switched"], flush=True)
        return resumed

    print("Launching competing producers", build, flush=True)
    began = time.monotonic_ns()
    with ExitStack() as stack:
        reconnect, after = stack.enter_context(link(p, 90.84, 0.17))
        peer = stack.enter_context(ExitStack())
        worker = stack.enter_context(ThreadPoolExecutor(max_workers=1))
        with link(p, 90.84, 0.17) as (connect, before):
            joining = worker.submit(peer.enter_context, launch("peer", r, [connect], first, 2))
            producer = stack.enter_context(launch("producer", p, [], usage, 1))
            short = joining.result()
            data.update(probes=probe(producer), peerProbes=probe(short))
            data["startupToProbesNs"] = time.monotonic_ns() - began
            wait_for(lambda: (tip(short)["block"] or 0) >= 4, 120, "no prefix", interval=0.2)
        data["split"] = tip(short)
        print("Link closed", data["split"], flush=True)
        recovering = worker.submit(compete)
        if burst:
            end = sustained.drive(cli, producer, data, lead, None, prepared)
        else:
            end = drive(cli, seed, details, producer, data, lead)
        final = recovering.result()
        wait_for(lambda: (tip(final)["slot"] or 0) >= end, 300, "relay behind", interval=0.5)
        data["peerEnd"] = tip(final)
        data["producerEnd"] = tip(producer)
        data["recoveredView"] = stake(final)
        data["links"] = [before, after]
        print("Recovered", data["peerEnd"], end, flush=True)

    for role, label, endpoint in (("producer", "chain", "producerEnd"), ("peer", "received", "peerEnd")):
        require(not timings(root / role / "events.jsonl")["InvalidBlock"], "unexpected rejection")
        data[label] = ancestry(root, role, data[endpoint])
    data.update(throughSlot=end, peakKiB=usage["producer"].ru_maxrss,
                peerPeakKiB=[first["peer"].ru_maxrss, usage["peer"].ru_maxrss])
    require(identity(binary, cli, signed) == build, "changed build")
    return data


def select(chain, tip, signed):
    """Follow successive header hashes, including any blocks beyond the demand cutoff."""
    rows = []
    previous, last = None, -1
    for i, raw in enumerate(chain):
        header, key, ids = decode_block(raw, missing=not signed)
        require((header[0], header[2]) == (i, previous) and header[1] > last,
                "wrong ancestry")
        previous, last = key, header[1]
        rows.append((header, key.hex(), ids))
    require(rows and tip == dict(block=len(rows)-1, slot=last, hash=previous.hex()), "wrong tip")
    return rows


def point(rows, observed):
    index = observed["block"]
    require(type(index) is int and 0 <= index < len(rows)
            and (rows[index][0][1], rows[index][1]) == (observed["slot"], observed["hash"]),
            "point off branch")
    return index


def intersection(a, b):
    n = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    require(0 < n < len(b) < len(a) and 0 < len(b)-n <= K, "no rollbackable fork")
    return n


def first_inputs(chain):
    for raw in chain:
        _, bodies, *_ = cbor2.loads(raw)[1]
        if bodies:
            return set(map(tuple, bodies[0][0]))
    raise ValueError("empty branch")


def discarded_branch(data, rows, common, expected, signed):
    from check_independent import tx_cases
    from election import combine, consensus, h
    from pair_input import trie
    from script_workload import SCRIPT
    from v2_network import distribution

    genesis = data["template"]["extraConfig"]
    pools = genesis["stakePools"]["data"]
    view = data["losingView"]
    go, active, mark = (distribution(view, field, pools)
                        for field in ("stakeGo", "stakeSet", "stakeMark"))
    roots = [go, go, active, mark]
    require(go == active == expected[0] and active != expected[2], "no divergent active stake")
    require(rows[-1][0][1] // EPOCH == 2, "discarded chain outside epoch two")
    ids, scripts, epochs = [], 0, set()
    altered = set()
    stake = read(DATA / "weights.json")[RANK-1]
    for i, (header, _, transactions) in enumerate(rows):
        slot = header[1]
        e = slot // EPOCH
        issuer = blake2b(header[3], digest_size=28).hexdigest()
        require(issuer in pools and pools[issuer]["vrf"] == h(header[4]).hex(),
                "unknown competing key")
        if i >= common:
            require(view["pools"][issuer]["stakeSet"] == stake,
                    "unexpected competing issuer stake")
            epochs.add(e)
        require(not transactions or common <= i and e == 0, "wrong spending epoch")
        _, bodies, witnesses, _, invalid = cbor2.loads(data["discarded"][i])[1]
        require(not invalid and len(witnesses) == len(transactions) == len(bodies),
                "invalid discarded body")
        for j, (body, witness) in enumerate(zip(bodies, witnesses, strict=True), len(ids)):
            require(all(output[0][0] == 0x60 or output[0][0] == 0x70 for output in body[1]),
                    "discarded spend changed delegation")
            require((5 in witness) == (j % 4 == 1), "wrong discarded redeemer position")
            if 5 in witness:
                require(set(witness[6]) == {SCRIPT}, "wrong competing script")
                scripts += 1
        ids += transactions
        state = consensus(e, *roots[e:e+2])
        tx = trie(transactions)
        commitment = combine(MAGIC, slot, e, tx, state)
        if signed:
            require(header[10] == commitment, "wrong discarded commitment")
        if transactions:
            tx_cases(transactions, context=(MAGIC, slot, e, commitment), state=state)
        if e:
            other = combine(MAGIC, slot, e, tx, consensus(e, *expected[e:e+2]))
            require(other != commitment, "stale view would pass")
            altered.add(e)
    with TRAFFIC.open() as stream:
        count = sum(int(r["transactions"]) for r in list(csv.DictReader(stream))[:SHORT_ROWS])
    require(epochs == {0, 1, 2} and altered == {1, 2} and scripts > 0
            and len(ids) == len(set(ids)) == count and ids == data["shortIds"]
            and data["shortRejection"] == "PlutusV2 evaluation failed", "incomplete fork")
    return dict(discardedBlocks=len(rows), discardedTransactions=count, discardedScripts=scripts,
                discardedRoots=[root.hex() for root in roots], rollbackBlocks=len(rows)-common)


def audit(data, signed, *, outputs=MAINNET_OUTPUTS, slot_ms=SLOT_MS, lead=LEAD, demand=None):
    from v2_network import distribution

    chain, peer, short = data["chain"], data["received"], data["discarded"]
    long_rows = select(chain, data["producerEnd"], signed)
    peer_rows = select(peer, data["peerEnd"], signed)
    short_rows = select(short, data["discard"], signed)
    common = intersection(chain, short)
    require(point(short_rows, data["split"]) < common and short_rows[common-1][0][1] < EPOCH,
            "partition missed the common prefix")
    before, opened = (point(long_rows, data[k]) for k in ("beforeRejoin", "opened"))
    switched = point(peer_rows, data["switched"])
    require(len(short) <= before <= opened and switched >= len(short), "no longer branch selected")
    limit = sum(header[1] <= data["throughSlot"] for header, *_ in long_rows)
    require(limit >= 1033 and long_rows[limit-1][0][1] == data["throughSlot"]
            and len(peer_rows) >= limit and chain[:limit] == peer[:limit]
            and opened < limit, "branch did not recover during workload")
    require(any(ids for _, _, ids in long_rows[opened:limit]), "no traffic on rejoin")
    require(data["probes"] == data["peerProbes"]
            and all(s["bytes"] > 0 and s["targetRttMs"] == 90.84 for s in data["links"])
            and len(data["links"]) == len(data["peerPeakKiB"]) == 2
            and all(p > 0 for p in data["peerPeakKiB"]), "missing peer observations")
    losing_inputs, winning_inputs = first_inputs(short), first_inputs(chain)
    require(len(losing_inputs) == 1 and len(winning_inputs) == (2 if demand else 1)
            and losing_inputs <= winning_inputs
            and not set(data["shortIds"]).intersection(t for row in data["batches"] for t in row),
            "no conflicting spend")
    result = audit_chain(data | dict(chain=chain[:limit]), signed=signed, heap=HEAP, lead=lead,
                         k=K, slot_ms=slot_ms, outputs=outputs, demand=demand)
    roots = list(map(bytes.fromhex, result["roots"]))
    registrations = data["template"]["extraConfig"]["stakePools"]["data"]
    e = data["peerEnd"]["slot"] // EPOCH
    restored = [distribution(data["recoveredView"], f, registrations)
                for f in ("stakeSet", "stakeMark")]
    require(restored == roots[e:e+2], "stale ledger after rejoin")
    result.update(discarded_branch(data, short_rows, common, roots, signed))
    result.update(commonBlocks=common, securityParam=K, peerPeakKiB=data["peerPeakKiB"],
                  linkBytes=[s["bytes"] for s in data["links"]],
                  plan=data.get("plan"), **{k:data[k] for k in
                    ("split", "discard", "beforeRejoin", "opened", "switched", "peerEnd")})
    return result


if __name__ == "__main__":
    main(trial, audit, __doc__, PILOT)
