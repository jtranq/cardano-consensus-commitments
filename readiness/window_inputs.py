"""Reforge the India workload at two rollback limits with one set of private keys."""

import argparse
from hashlib import sha256
from itertools import islice
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import cbor2

from forge_replay import setup, read, write
from fork_runner import schedule
from integrated import DATA
from long_sync import encode, read_cbor
from long_sync_report import payment_block
from measure import h
from relay_replay import CONFIG, forge, restore, schedule_digest, verify_configs

LIMITS = (400, 700)
MODES = ("off", "on")
SOURCE = DATA / "sites/live"
BLOCKS = 1026


def payments():
    chain = read_cbor(SOURCE, "chain")
    stream = iter(tx for batch in chain["payments"] for tx in batch)
    plan = []
    for i, (row, header) in enumerate(
        zip(chain["samples"], chain["headers"], strict=True)
    ):
        batch = list(islice(stream, row["txs"]))
        if row["height"] != i or len(batch) != row["txs"]:
            raise ValueError("changed payment layout")

        if tuple(cbor2.loads(header)[0][6:8]) != payment_block(batch)[1]:
            raise ValueError("body does not match the original signed header")
        plan.append((i, batch))
    txs = [tx for _, batch in plan for tx in batch]
    if (len(plan), len(txs), sum(6 in cbor2.loads(tx)[1] for tx in txs)) != (
        BLOCKS,
        8919,
        2230,
    ):
        raise ValueError("wrong Plutus workload")
    if next(stream, None) is not None:
        raise ValueError("extra transactions")
    return sha256((SOURCE / "chain.cbor.gz").read_bytes()).hexdigest(), plan


def set_limit(root, k):
    config = read(root / "config.json")
    for era in ("Byron", "Shelley"):
        path = root / (era.lower() + "-genesis.json")
        g = read(path)
        if era == "Byron":
            g["protocolConsts"]["k"] = k
        else:
            g["securityParam"] = k
        write(path, g)
        raw = (
            json.dumps(g, sort_keys=True, separators=(",", ":")).encode()
            if era == "Byron"
            else path.read_bytes()
        )
        config[era + "GenesisHash"] = h(raw).hex()
    write(root / "config.json", config)


def normalized(files):
    # Compare even the bootstrap keys, start times, roster and protocol parameters.
    result = {key: json.loads(raw) for key, raw in files.items()}
    del result["shelley-genesis.json"]["securityParam"]
    del result["byron-genesis.json"]["protocolConsts"]["k"]
    del (
        result["config.json"]["ByronGenesisHash"],
        result["config.json"]["ShelleyGenesisHash"],
    )
    return result


def generate(folder, cli, meter):
    source, plan = payments()
    folder.mkdir()
    pairs, keys = {}, {}
    with TemporaryDirectory(dir=folder) as tmp:
        work = Path(tmp)
        first = next(tx for _, batch in plan for tx in batch)
        setup(cli, work, first, k=LIMITS[0], scripted=True)
        for k in LIMITS:
            headers, files = {}, {}
            for mode in MODES:
                origin = work / ("full-" + mode)
                set_limit(origin, k)
                target = work / f"{k}-{mode}"
                headers[mode] = forge(work, meter, plan, mode, target)
                files[mode] = {name: (target / name).read_bytes() for name in CONFIG}
                keys[k, mode] = schedule(target)
            pairs[k] = dict(headers=headers, files=files)
        encode(folder / "inputs.cbor.gz", dict(source=source, pairs=pairs))
        if inspect(folder) != keys:
            raise ValueError("chain changed during export")


def inspect(folder, dest=None):
    inputs = read_cbor(folder, "inputs")
    source, plan = payments()
    if inputs["source"] != source or set(inputs["pairs"]) != set(LIMITS):
        raise ValueError("wrong source or limit")
    keys, reference = {}, {}
    if dest is not None:
        dest.mkdir()
    for k in LIMITS:
        pair = inputs["pairs"][k]
        files, headers = pair["files"], pair["headers"]
        stake = verify_configs(files, modes=MODES, security_param=k)
        if set(headers) != set(MODES) or any(
            len(b) - len(a) != 34
            for a, b in zip(headers["off"], headers["on"], strict=True)
        ):
            raise ValueError("unexpected header extension")
        for mode in MODES:
            config = normalized(files[mode])
            if reference.setdefault(mode, config) != config:
                raise ValueError("genesis changed beyond the rollback limit")
            args = files, plan, mode, headers[mode], stake
            keys[k, mode] = schedule_digest(*args)
            if dest is not None:
                target = dest / f"{k}-{mode}"
                restore(target, *args)
                if schedule(target) != keys[k, mode]:
                    raise ValueError("restored chain changed")
    return keys


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--generate", nargs=2, metavar=("CLI", "METER"), type=Path)
    args = parser.parse_args()
    if args.generate:
        generate(args.folder.resolve(), *(x.resolve() for x in args.generate))
    else:
        print(inspect(args.folder))
