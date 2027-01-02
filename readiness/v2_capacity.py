"""Preflight the large v2 test fixture with one unmodified Linux release node."""

import argparse
from contextlib import closing
import csv
import gzip
from hashlib import blake2b, sha256
import json
from pathlib import Path
import time
from tempfile import TemporaryDirectory

import cbor2

from candidate_network import MAINNET_OUTPUTS, probes, reject_wrong_answer, sample_outputs, seed_outputs
from cluster import PAYMENT, generate, node, ports, query, read, wait_for, write
from election_trial import MAGIC, decode_block, ordered, require
from integrated import DATA
from linux_trial import digest
from script_workload import TRAFFIC, scripted
from sites_report import initial_weights
from testnet import next_adoption
from v2_network import linked_roots
from workload import Submission, network, populate

K, SLOT_MS, LEAD, HEAP, BATCHES = 700, 10, 240, 11264, 1024
NODE_SHA256 = "811e12bbc9bb035fa8f840d3fdab205abd53a2a46031a4eb05f434451f189ceb"
CLI_SHA256 = "0771f329071435929266996d774da21c085e58cdbd24c0da43aaae047e0a81fb"


def trial(binary, cli, work):
    require((digest(binary), digest(cli)) == (NODE_SHA256, CLI_SHA256), "wrong release tools")
    weights = read(DATA / "weights.json")
    seed, root = work / "seed", work / "network"
    generate(cli, seed, magic=MAGIC)
    details = populate(seed, weights)
    start = int(time.time()) + LEAD
    network(seed, seed, root, MAGIC, k=K, slot=SLOT_MS / 1000, start=start)
    template = read(root / "shelley-genesis.json")
    genesis = seed_outputs(root, MAINNET_OUTPUTS, stream=True)
    inputs = root / "funds.json"
    record = dict(binary=digest(binary), cli=digest(cli), traffic=digest(TRAFFIC),
                  genesis=genesis, template=template, snapshots={},
                  fundsBytes=inputs.stat().st_size, fundsSha256=digest(inputs))
    print("Fixture ready", record["fundsBytes"], flush=True)
    usage = {}
    begin = time.monotonic_ns()
    with node(binary, seed, root, "producer", ports(1)[0], [], 1, ipc=True, usage=usage,
              heap_mib=HEAP, startup_timeout=600, shutdown_timeout=300) as log:
        record["probes"] = sample_outputs(cli, log, MAINNET_OUTPUTS, weights, magic=MAGIC)
        record["startupToProbesNs"] = time.monotonic_ns() - begin
        print("Loaded dormant outputs", record["startupToProbesNs"], flush=True)
        end = drive(cli, seed, details, log, record, LEAD)
    record["peakKiB"] = usage["producer"].ru_maxrss
    record["chain"] = [bytes(r[4]) for r in ordered(root, "producer") if r[1][1] <= end]
    require(record["chain"] and decode_block(record["chain"][-1], True)[0][1] == end,
            "missing last block")
    require(record["binary"] == digest(binary) and record["cli"] == digest(cli), "tools changed")
    return record


def submit_demand(conn, payment, record):
    """Only a typed mempool time rejection for this exact ID permits one retry."""
    response = conn.exchange(6, [0, [6, cbor2.CBORTag(24, payment.tx)]])
    match response:
        case [1]:
            return
        case [2, [[6, [[7, str() as reason]]]]] if (
                reason.startswith("MempoolTxTooSlow (")
                and f'SafeHash "{payment.txid.hex()}"' in reason):
            record.setdefault("slowSubmissions", []).append(dict(tx=payment.txid.hex(), reason=reason))
            print("Retrying once after explicit rejection", reason, flush=True)
            conn.submit(payment.tx)
        case _:
            raise ValueError(f"transaction rejected {str(response)[:320]}")


def drive(cli, seed, details, log, record, lead, observe=None):
    """Submit the fixed schedule at adopted blocks. The observer may manage a relay."""
    model = query(cli, log, MAGIC, "protocol-parameters")["costModels"]["PlutusV2"]
    schedule, bad = scripted(seed, details, model, BATCHES)
    record["batches"] = [[p.txid for p in batch] for batch in schedule]
    sent = 0
    with log.open() as stream, closing(
            Submission(log.parent / "node.socket", MAGIC, timeout=120)) as conn:
        for cursor in range(BATCHES + 512):
            block = wait_for(lambda: next_adoption(stream), lead + 120 if not cursor else 120,
                             "producer stopped")
            end = block["slot"]
            epoch = end // (K * 20)
            if epoch not in record["snapshots"]:
                snapshot = query(cli, log, MAGIC, "stake-snapshot", "--all-stake-pools")
                record["snapshots"][epoch] = snapshot
                print("Epoch", epoch, "slot", end, "block", cursor, "sent", sent, flush=True)
            if observe is not None:
                observe(cursor, epoch)
            if cursor < BATCHES:
                for payment in schedule[cursor]:
                    if sent == 1:
                        record["rejection"] = reject_wrong_answer(conn, bad)
                    submit_demand(conn, payment, record)
                    sent += 1
            if cursor >= BATCHES + 8 and epoch >= 2:
                break
        else:
            raise TimeoutError("did not cross two boundaries")
    return end


def regenerate(record, outputs=MAINNET_OUTPUTS):
    """Reproduce both hashed files from public inputs. No node or secret keys needed."""
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        write(root / "config.json", {})
        write(root / "shelley-genesis.json", record["template"])
        genesis = seed_outputs(root, outputs, stream=True)
        funds = root / "funds.json"
        require(genesis == record["genesis"] and funds.stat().st_size == record["fundsBytes"]
                and digest(funds) == record["fundsSha256"], "different full-size genesis")
        # The fixture is a flat object with hex keys and integral balances.
        with funds.open("rb") as stream:
            entries = 1 + sum(chunk.count(b",") for chunk in iter(lambda: stream.read(1 << 20), b""))
        require(entries == outputs, "wrong output count")


def audit(record):
    """Check the stock chain, including its absence of a signed commitment."""
    require((record["binary"], record["cli"]) == (NODE_SHA256, CLI_SHA256), "wrong release identity")
    return audit_chain(record, signed=False, heap=HEAP, lead=LEAD)


def audit_chain(record, *, signed, heap, lead, fault=None, k=K, slot_ms=SLOT_MS,
                outputs=MAINNET_OUTPUTS, demand=None):
    """The caller selects the wire format and any explicitly requested negative fixture."""
    from check_independent import pools, tx_cases
    from election import combine, consensus, h
    from pair_input import trie
    from script_workload import SCRIPT
    from v2_network import entries

    require(fault is None or (signed and fault in ("missing", "incorrect")), "unknown control")
    weights = read(DATA / "weights.json")
    added = demand.count if demand else 0
    markers = dict.fromkeys(probes(outputs - added, weights), 2_000_000)
    require(record["probes"] == markers, "dormant output probes")
    snapshots = record["snapshots"]
    require(sorted((r["stakeSet"] for r in snapshots[0]["pools"].values()), reverse=True) == weights,
            "unexpected starting weights")
    genesis = record["template"]
    require(genesis["networkMagic"] == MAGIC and genesis["slotLength"] == slot_ms / 1000
            and genesis["activeSlotsCoeff"] == 0.99 and genesis["epochLength"] == 20 * K
            and genesis["securityParam"] == k, "wrong network")
    current = {bytes.fromhex(pool): v["stakeSet"] for pool, v in snapshots[0]["pools"].items()}
    predicted = initial_weights(genesis)
    require(predicted == current, "stake differs from funded credentials")
    delegates = genesis["extraConfig"]["stakeCredentials"]["data"]
    registrations = genesis["extraConfig"]["stakePools"]["data"]
    roots = linked_roots(snapshots, registrations)
    batches = record["batches"]
    if demand:
        demand.check_batches(record)
    else:
        with TRAFFIC.open() as stream:
            expected = [int(row["transactions"]) for row in csv.DictReader(stream)]
        require(record["traffic"] == digest(TRAFFIC) and len(batches) == BATCHES
                and list(map(len, batches)) == expected, "demand differs from fixture")
    schedule = [tx for batch in batches for tx in batch]
    require(len(set(schedule)) == len(schedule), "duplicate payment")
    deposits = {batch[0] for batch in batches if batch}
    per_epoch = [dict(blocks=0, transactions=0, scripts=0, deposits=0) for _ in snapshots]
    parent, last, seen = None, -1, []
    trace = sha256()
    openings = []
    failures = []
    for i, raw in enumerate(record["chain"]):
        header, bodies, witnesses, auxiliary, invalid = cbor2.loads(raw)[1]
        control = fault if header[0][1] // (K * 20) == 2 and bodies else None
        omitted = not signed or control == "missing"
        body, key, ids = decode_block(raw, missing=omitted)
        height, slot, previous = body[:3]
        require(len(body) == (10 if omitted else 11) and (height, previous) == (i, parent)
                and slot > last, "wrong wire format or chain")
        parent, last = key, slot
        e = slot // (K * 20)
        require(e < len(snapshots), "missing snapshot")
        issuer = blake2b(body[3], digest_size=28).hexdigest()
        require(issuer in registrations and snapshots[e]["pools"][issuer]["stakeSet"] > 0
                and registrations[issuer]["vrf"] == h(body[4]).hex(), "wrong producer view")
        row = per_epoch[e]
        row["blocks"] += 1
        row["transactions"] += len(ids)
        row["deposits"] += sum(tx in deposits for tx in ids)
        require(not invalid and len(witnesses) == len(ids) == len(bodies), "invalid transaction")
        # Recover the exact epoch-two set from the initial delegation map and
        # the deposits actually included before the first boundary.
        if e == 0:
            for txid, transaction in zip(ids, bodies, strict=True):
                if txid in deposits:
                    output = transaction[1][1]
                    address = output[0]
                    require(output[1] == PAYMENT and len(address) == 57 and address[0] == 0,
                            "unexpected base-address deposit")
                    pool = bytes.fromhex(delegates[address[-28:].hex()])
                    predicted[pool] += PAYMENT
        if demand:
            row["scripts"] += demand.block(raw, body, bodies, witnesses, auxiliary, ids)
        else:
            for index, witness in enumerate(witnesses, len(seen)):
                scripted_tx = index % 4 == 1
                require((5 in witness) == scripted_tx, "wrong redeemer position")
                if scripted_tx:
                    require(set(witness[6]) == {SCRIPT}, "unexpected Plutus V2 script")
                    row["scripts"] += 1
        seen.extend(ids)
        pair = consensus(e, *roots[e:e+2])
        tx = trie(ids)
        commitment = combine(MAGIC, slot, e, tx, pair)
        if control:
            supplied = None
            if control == "incorrect":
                bad = consensus(e, roots[e], h(roots[e+1]))
                supplied = combine(MAGIC, slot, e, tx, bad)
                require(body[10] == supplied != commitment, "different false forecast")
            failures.append(dict(height=i, slot=slot, hash=key.hex(), parent=previous.hex(),
                                 transactions=len(ids), expected=commitment.hex(),
                                 supplied=None if omitted else supplied.hex()))
        elif signed:
            require(body[10] == commitment, "signed commitment mismatch")
        context = MAGIC, slot, e, commitment
        if signed and row["blocks"] == 1:
            tables = [entries(snapshots[e], f, registrations) for f in ("stakeSet", "stakeMark")]
            openings.append(pools(tables, context, tx))
        if ids:
            tx_cases(ids, context=context, state=pair)
        trace.update(commitment)
    require(seen == schedule and all(r["blocks"] for r in per_epoch), "missing demand or block")
    require(all(r["scripts"] for r in per_epoch[:3])
            and record["rejection"] == "PlutusV2 evaluation failed", "missing script coverage")
    delta = snapshots[2]["total"]["stakeSet"] - snapshots[0]["total"]["stakeSet"]
    require(delta == PAYMENT * per_epoch[0]["deposits"] > 0, "wrong promoted stake")
    require(predicted == {bytes.fromhex(p): v["stakeSet"] for p, v in snapshots[2]["pools"].items()},
            "wrong promoted pool weights")
    details = (dict(commitmentsSha256=trace.hexdigest(), boundaryProofs=openings) if signed
               else dict(hypotheticalSha256=trace.hexdigest()))
    if fault:
        require(failures and failures[0]["height"] + 1 < len(record["chain"]),
                "missing nonempty control or descendant")
        details = dict(control=fault, firstInvalid=failures[0], invalidBlocks=len(failures),
                       expectedSha256=trace.hexdigest(), expectedBoundaryProofs=openings)
    if "slowSubmissions" in record:
        slow = record["slowSubmissions"]
        retried = {s["tx"] for s in slow}
        require(slow and len(slow) == len(retried) and retried <= {tx.hex() for tx in seen}
                and all(s["reason"].startswith("MempoolTxTooSlow (")
                        and f'SafeHash "{s["tx"]}"' in s["reason"] for s in slow),
                "wrong submission retry")
        details["slowSubmissions"] = slow
    scripts = demand.finish() if demand else dict(scriptBlake2b256=h(SCRIPT).hex())
    return dict(tool="control" if fault else ("candidate" if signed else "stock"),
                signedCommitments=signed and fault is None,
                networkMagic=MAGIC, heapLimitMiB=heap,
                slotMs=slot_ms, epochLength=K * 20, leadSeconds=lead, outputs=outputs,
                pools=len(weights), demandRows=len(batches), perEpoch=per_epoch,
                transactions=len(seen), scripts=sum(r["scripts"] for r in per_epoch),
                blocks=len(record["chain"]), tip=parent.hex(), lastSlot=last,
                firstStakeChange=delta, **details,
                roots=[r.hex() for r in roots], **scripts,
                **{k: record[k] for k in ("binary", "cli", "traffic", "fundsBytes", "fundsSha256",
                                          "genesis", "probes", "startupToProbesNs", "peakKiB", "rejection")})


def report(folder):
    raw = (folder / "capacity.cbor.gz").read_bytes()
    record = cbor2.loads(gzip.decompress(raw))
    regenerate(record)
    return audit(record) | dict(archiveSha256=sha256(raw).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--run", nargs=2, type=Path, metavar=("NODE", "CLI"))
    args = parser.parse_args()
    target = args.output / "summary.json"
    if args.run:
        args.output.mkdir(parents=True)
        with TemporaryDirectory() as tmp:
            data = trial(*(p.resolve() for p in args.run), Path(tmp))
        (args.output / "capacity.cbor.gz").write_bytes(gzip.compress(cbor2.dumps(data), mtime=0))
    result = report(args.output)
    if args.run:
        target.write_text(json.dumps(result, indent=2) + "\n")
    require(result == read(target), "changed preflight")
    print(json.dumps(result, indent=2))
