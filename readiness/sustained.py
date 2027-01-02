"""Derive a contiguous load trace from stock replay and build spendable test inputs."""

from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from struct import Struct

import cbor2
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import zstandard

from script_workload import COLLATERAL, FEE
from workload import PAYMENT, Payment, digest, padding, read, write

HISTORY = Path(__file__).resolve().parents[1] / "results/qualification/stock-history.bin.zst"
PIN = "043aeea93aa9d01ba1f79ec088f1b2f3c814afc8520153a1b71330861132997e"
MODEL = "e2f68ce3ac876b54e6e344cc09ee2749e1a0b1e12ac35d053e09ffd3547f87b7"
OBS = Struct(">6Q")
ROWS = 4096
STOP, MIN_OFFLINE = 2600, 96
BURST_START, BURST_ROWS = 2597, 1024
FUND = 2_000_000
BUDGET = [1_500_000, 650_000_000]
# aiken uplc encode --cbor --hex readiness/{variable_sum,hash_chain}.uplc
SUM = bytes.fromhex(
    "5836010000222325333573466e1ccc004004dd68021bad003149858894ccd5cd19b8700148000520001337000026600400466e0400520021"
)
HASH = bytes.fromhex(
    "5835010000222325333573466e3ccc004005208006375c0082930b112999ab9a3370e002900009bae004137286600400466e0400520021"
)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def totals(rows):
    return tuple(sum(col) for col in list(zip(*rows))[2:])


@lru_cache(maxsize=2)
def window(length=ROWS):
    """Maximize the lowest of four ratios to the full-sample means. Ties go to the first."""
    require(length in (ROWS, 2*ROWS), "unregistered demand length")
    raw = zstandard.ZstdDecompressor().decompress(HISTORY.read_bytes())
    require(len(raw) == 638103 * OBS.size and sha256(raw).hexdigest() == PIN, "different history")
    chunks = []
    for offset in range(0, len(raw), length * OBS.size):
        chunk = raw[offset:offset+length * OBS.size]
        chunks.append(totals(OBS.iter_unpack(chunk)))
    baseline = tuple(map(sum, zip(*chunks)))
    count = len(raw) // (length * OBS.size)

    def score(i):
        return min(Fraction(x, y) for x, y in zip(chunks[i], baseline, strict=True))

    start = length * max(range(count), key=score)
    return tuple(OBS.iter_unpack(raw[start*OBS.size:(start+length)*OBS.size])), baseline, start


def selection(burst=False, *, extended=False):
    rows, baseline, offset = window()
    if extended:
        longer = window(2 * ROWS)
        require(not burst and longer[0][:ROWS] == rows and longer[2] == offset,
                "extended window lost its original prefix")
        return longer
    if burst:
        # First row from 2560 onward that schedules a script on the second
        # transaction after reserving the initial collateral-creating transfer.
        rows = rows[BURST_START:BURST_START+BURST_ROWS]
        offset += BURST_START
    return rows, baseline, offset


@dataclass(frozen=True)
class Spend:
    deposit: bool
    width: int
    script: bytes | None
    datum: int | bytes | None
    answer: int | bytes | None


def layout(rows):
    """Carry unused demand forward and spread invocations within each batch."""
    steps = BUDGET[1]
    emitted = required = 0
    plan = []
    for i, (_, _, _, n, size, target) in enumerate(rows):
        required += target
        room = n - (i == 0)
        require(room >= 0, "first transaction must create collateral")
        count = min(room, (required + steps//2)//steps - emitted)
        for j in range(n):
            position = j - (i == 0)
            script = datum = answer = None
            if position >= 0 and position*count//room < (position+1)*count//room:
                if emitted % 2:
                    script = HASH
                    answer = datum = len(plan).to_bytes(8, "big")
                    for _ in range(384):
                        datum = digest(datum)
                else:
                    script = SUM
                    datum = 384 + (len(plan) % 33)
                    answer = datum * (datum + 1) // 2
                emitted += 1
            plan.append(Spend(j == 0, size // n, script, datum, answer))
    require(len(plan) > 1 and plan[1].script == SUM, "missing first script control")
    return plan


def fund(seed, rows):
    """Replace part of the dormant fixture with distinct one-use enterprise addresses."""
    path = seed / "shelley-genesis.json"
    genesis = read(path)
    funds = genesis["extraConfig"]["initialFunds"]["data"]
    keys = []
    for _ in range(sum(r[3] for r in rows)):
        key = Ed25519PrivateKey.generate()
        address = b"\x60" + digest(key.public_key().public_bytes_raw(), 28)
        require(address.hex() not in funds, "duplicate enterprise key")
        funds[address.hex()] = FUND
        keys.append(key)
    write(path, genesis)
    return keys


def check_model(model):
    require(sha256(cbor2.dumps(model)).hexdigest() == MODEL, "unexpected Plutus V2 cost model")


def payment(keys, prev, fresh, outputs, collateral, spend, model, *, wrong=False):
    body = {0: cbor2.CBORTag(258, [[tx, 0] for tx in sorted((prev, fresh))]), 1: outputs, 2: FEE}
    witness = {}
    if spend.script:
        redeemers = {(0, int(fresh < prev)): [0 if wrong else spend.answer, BUDGET]}
        body[11] = digest(cbor2.dumps(redeemers) + cbor2.dumps({1: model}))
        body[13] = cbor2.CBORTag(258, [[collateral, 2]])
        witness[5] = redeemers
        witness[6] = cbor2.CBORTag(258, [spend.script])
    aux = padding(spend.width - len(cbor2.dumps([body, witness, True, None])) - 207)
    if aux is not None:
        body[7] = digest(cbor2.dumps(aux))
    txid = digest(cbor2.dumps(body))
    witness[0] = cbor2.CBORTag(258, [[k.public_key().public_bytes_raw(), k.sign(txid)] for k in keys])
    raw = cbor2.dumps([body, witness, True, aux])
    require(len(raw) <= 16384, "oversized transaction")
    return Payment(raw, txid)


def build(seed, details, model, rows, keys):
    check_model(model)
    source, recipient, balance = details
    source = bytes.fromhex(source)
    primary = read(seed / "utxo-keys/utxo1/utxo.skey")
    key = Ed25519PrivateKey.from_private_bytes(cbor2.loads(bytes.fromhex(primary["cborHex"])))
    require(digest(key.public_key().public_bytes_raw(), 28) == source[1:], "wrong genesis signer")
    plan = layout(rows)
    prev, collateral = digest(source), None
    txs = []
    for i, (spend, extra) in enumerate(zip(plan, keys, strict=True)):
        fresh = digest(b"\x60" + digest(extra.public_key().public_bytes_raw(), 28))
        balance += FUND - FEE - spend.deposit * PAYMENT - (i == 0) * COLLATERAL
        require(balance >= COLLATERAL, "insufficient funds")
        change = {0: source, 1: balance}
        if i+1 < len(plan) and (nxt := plan[i+1]).script:
            change[0] = b"\x70" + digest(b"\x02" + nxt.script, 28)
            change[2] = [1, cbor2.CBORTag(24, cbor2.dumps(nxt.datum))]
        outputs = [change]
        if spend.deposit:
            outputs.append({0: bytes.fromhex(recipient), 1: PAYMENT})
        if i == 0:
            outputs.append({0: source, 1: COLLATERAL})
        args = (key, extra), prev, fresh, outputs, collateral, spend, model
        if i == 1:
            bad = payment(*args, wrong=True)
        tx = payment(*args)
        txs.append(tx)
        prev = tx.txid
        if i == 0:
            collateral = prev
    batches, cursor = [], 0
    for row in rows:
        batches.append(txs[cursor:cursor+row[3]])
        cursor += row[3]
    return batches, bad


def distribution(values):
    ordered = sorted(values)
    return dict(total=sum(ordered), zero=ordered.count(0),
                **{f"p{q}": ordered[(q*len(ordered)-1)//100] for q in (50, 95, 99)},
                maximum=ordered[-1])


def describe(rows):
    return dict(blocks=len(rows), transactions=distribution(row[3] for row in rows),
                blockBytes=distribution(row[2] for row in rows),
                steps=distribution(row[5] for row in rows))


def backlog(rows, observed):
    """Row i becomes eligible just after height i. Compare to inclusions through i+1."""
    require(len(observed) >= len(rows)+9, "incomplete observation period")
    scheduled = included = worst = 0
    for i, row in enumerate(rows):
        scheduled += row[3]
        included += observed[i+1][3]
        require(included <= scheduled, "premature inclusion")
        worst = max(worst, scheduled - included)
    cutoff = len(rows)+9
    remaining = scheduled - sum(r[3] for r in observed[:cutoff])
    require(not observed[0][3] and 0 <= remaining <= worst, "inconsistent backlog")
    return dict(peak=worst, afterDemand=scheduled-included, afterEightMore=remaining,
                extraBlocks=len(observed)-cutoff)


def reference(burst=False, *, extended=False):
    rows, baseline, start = selection(burst, extended=extended)
    return dict(observationsSha256=PIN, offset=start, firstSlot=rows[0][0], lastSlot=rows[-1][0],
                transactionBytes=totals(rows)[2], **describe(rows),
                baseline=dict(blocks=638103, blockBytes=baseline[0], transactions=baseline[1],
                              transactionBytes=baseline[2], steps=baseline[3]))


class Audit:
    """Reconstruct activity from adopted CBOR, including input ownership and script budgets."""

    def __init__(self, *, burst=False, extended=False):
        self.burst = burst
        self.extended = extended
        self.rows = selection(burst, extended=extended)[0]
        self.plan = layout(self.rows)
        self.count = len(self.plan)
        self.target = [i for i, r in enumerate(self.rows) for _ in range(r[3])]
        self.observed, self.lags = [], []
        self.scripts = {SUM: 0, HASH: 0}

    def check_batches(self, record):
        require(record["traffic"] == sha256(HISTORY.read_bytes()).hexdigest()
                and list(map(len, record["batches"])) == [r[3] for r in self.rows],
                "different historical demand")
        check_model(record["model"])
        self.language = cbor2.dumps({1: record["model"]})
        extra = record["template"]["extraConfig"]
        funds = {bytes.fromhex(k): v for k, v in extra["initialFunds"]["data"].items() if len(k) == 58}
        (self.source,) = (a for a, v in funds.items() if v != FUND)
        self.balance = funds.pop(self.source)
        require(len(funds) == self.count and all(a[0] == 0x60 and v == FUND for a, v in funds.items()),
                "incorrect spendable genesis")
        self.funds = set(funds)
        self.delegates = extra["stakeCredentials"]["data"]
        self.prev = digest(self.source)

    def transaction(self, i, txid, body, witness, aux):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

        spend = self.plan[i]
        signers = set()
        for key, signature in witness[0]:
            Ed25519PublicKey.from_public_bytes(key).verify(signature, txid)
            signers.add(b"\x60" + digest(key, 28))
        require(self.source in signers and len(signers) == len(witness[0]) == 2, "wrong signers")
        (address,) = signers - {self.source}
        fresh = digest(address)
        require(address in self.funds and body[0] == {(self.prev, 0), (fresh, 0)},
                "missing or reused genesis input")
        bare = [{k: v for k, v in body.items() if k != 7},
                {k: v for k, v in witness.items() if k != 0}, True, None]
        require(padding(spend.width - len(cbor2.dumps(bare)) - 207) == aux,
                "different metadata padding")
        self.funds.remove(address)
        self.balance += FUND - FEE - spend.deposit * PAYMENT - (i == 0) * COLLATERAL
        required = {0, 1, 2}
        if aux is not None:
            required.add(7)
            require(body[7] == digest(cbor2.dumps(aux)), "metadata hash")
        if spend.script:
            redeemers = {(0, int(fresh < self.prev)): [spend.answer, BUDGET]}
            require(set(witness) == {0, 5, 6} and witness[6] == {spend.script}
                    and witness[5] == redeemers and body[13] == {(self.collateral, 2)}
                    and body[11] == digest(cbor2.dumps(redeemers) + self.language),
                    "wrong script, collateral, redeemer or budget")
            required.update((11, 13))
            self.scripts[spend.script] += 1
        else:
            require(set(witness) == {0}, "unexpected witness")
        outputs = body[1]
        require(set(body) == required and body[2] == FEE
                and len(outputs) == 1 + spend.deposit + (i == 0), "unexpected transfer")
        change = {0: self.source, 1: self.balance}
        if i+1 < self.count and (nxt := self.plan[i+1]).script:
            change[0] = b"\x70" + digest(b"\x02" + nxt.script, 28)
            change[2] = [1, cbor2.CBORTag(24, cbor2.dumps(nxt.datum))]
        require(outputs[0] == change, "unexpected change or datum")
        if spend.deposit:
            target = outputs[1][0]
            require(len(target) == 57 and target[0] == 0 and target[-28:].hex() in self.delegates
                    and outputs[1] == {0: target, 1: PAYMENT}, "invalid deposit")
        if i == 0:
            require(outputs[2] == {0: self.source, 1: COLLATERAL}, "wrong collateral output")
            self.collateral = txid
        self.prev = txid
        return int(spend.script is not None)

    def block(self, raw, header, bodies, witnesses, auxiliary, ids):
        num = 0
        require(set(auxiliary) <= set(range(len(ids))), "unexpected metadata")
        for j, txid in enumerate(ids):
            i = len(self.lags)
            require(i < self.count and header[0] > self.target[i], "transfer before demand")
            self.lags.append(header[0] - self.target[i])
            num += self.transaction(i, txid, bodies[j], witnesses[j], auxiliary.get(j))
        gap = header[1] - (self.observed[-1][0] if self.observed else 0)
        self.observed.append((header[1], gap, len(raw), len(ids), header[6], num * BUDGET[1]))
        return num

    def finish(self):
        require(not self.funds and len(self.lags) == self.count, "missing funded spends")
        result = describe(self.observed)
        require(result["transactions"]["total"] == self.count
                and abs(result["steps"]["total"] - totals(self.rows)[3]) <= BUDGET[1]//2,
                "unmatched demand")
        return dict(workload=dict(mainnet=reference(self.burst, extended=self.extended),
                    adopted=result, freshInputs=self.count,
                    backlog=backlog(self.rows, self.observed),
                    blockBodyBytes=totals(self.observed)[2],
                    scriptCounts={digest(k).hex(): n for k, n in self.scripts.items()},
                    blockLag=distribution(self.lags)))


def prepare(seed, details, rows):
    keys = fund(seed, rows)
    model = read(seed / "alonzo-genesis.json")["extraConfig"]["costModels"]["PlutusV2"]
    return build(seed, details, model, rows, keys)


def drive(cli, log, record, lead, observe, prepared):
    """Read adoptions independently of the serialized node-to-client submission queue."""
    from collections import deque
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import closing
    from candidate_network import reject_wrong_answer
    from cluster import query, wait_for
    from election_trial import MAGIC
    from testnet import next_adoption
    from v2_capacity import K, submit_demand
    from workload import Submission

    model = query(cli, log, MAGIC, "protocol-parameters")["costModels"]["PlutusV2"]
    check_model(model)
    record["model"] = model
    schedule, bad = prepared
    record["batches"] = [[p.txid for p in batch] for batch in schedule]
    total = sum(map(len, schedule))
    sent = adopted = 0
    pending = deque()

    def submit(batch):
        nonlocal sent
        for payment in batch:
            if sent == 1:
                record["rejection"] = reject_wrong_answer(conn, bad)
            submit_demand(conn, payment, record)
            sent += 1

    with log.open() as stream, closing(Submission(log.parent / "node.socket", MAGIC, timeout=120)) as conn:
        worker = ThreadPoolExecutor(max_workers=1)
        try:
            for cursor in range(2 * len(schedule)):
                while pending and pending[0].done():
                    pending.popleft().result()
                block = wait_for(lambda: next_adoption(stream), 120 if cursor else lead+120,
                                 "producer stopped")
                adopted += len(block["txIds"])
                epoch = block["slot"] // (K * 20)
                if epoch not in record["snapshots"]:
                    snapshot = query(cli, log, MAGIC, "stake-snapshot", "--all-stake-pools")
                    record["snapshots"][epoch] = snapshot
                    print("Epoch", epoch, "slot", block["slot"], "height", cursor,
                          "sent", sent, "included", adopted, flush=True)
                if observe is not None:
                    observe(cursor, epoch)
                if cursor < len(schedule) and schedule[cursor]:
                    pending.append(worker.submit(submit, schedule[cursor]))
                if cursor == len(schedule) + 8:
                    print("Initial cutoff", cursor, "sent", sent, "included", adopted, flush=True)
                if cursor >= len(schedule) + 8 and adopted == total:
                    for future in pending:
                        future.result()
                    require(sent == total, "incomplete submissions")
                    return block["slot"]
            raise TimeoutError("demand still outstanding after a second full window")
        finally:
            worker.shutdown(cancel_futures=True)
