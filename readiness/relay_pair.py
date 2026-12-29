"""Sign or restore two relay chains over the same archived payment stream."""

import argparse
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from forge_replay import setup
from fork_runner import schedule
from integrated import DATA
from long_sync import encode, read_cbor
from relay_fixture import BLOCKS, traffic
from relay_replay import (
    CONFIG,
    REPLAY_K,
    forge,
    restore,
    schedule_digest,
    verify_configs,
)

SOURCE = DATA / "qualification/calibration"
MODES = ("off", "on")


def payments():
    digest = sha256((SOURCE / "chain.cbor.gz").read_bytes()).hexdigest()
    plan = list(enumerate(read_cbor(SOURCE, "chain")["payments"]))
    for (_, batch), row in zip(plan, traffic(), strict=True):
        if len(batch) != int(row["transactions"]):
            raise ValueError("unexpected demand")
    return digest, plan


def generate(folder, cli, meter):
    digest, plan = payments()
    folder.mkdir()
    with TemporaryDirectory(dir=folder) as tmp:
        work = Path(tmp)
        first = next(tx for _, batch in plan for tx in batch)
        setup(cli, work, first, k=REPLAY_K)
        headers = {}
        files = {}
        for mode in MODES:
            target = work / mode
            headers[mode] = forge(work, meter, plan, mode, target)
            files[mode] = {name: (target / name).read_bytes() for name in CONFIG}
        encode(
            folder / "pair.cbor.gz",
            dict(source=digest, files=files, headers=headers),
        )
        if inspect(folder) != {mode: schedule(work / mode) for mode in MODES}:
            raise ValueError("changed chain after export")


def inspect(folder, dest=None):
    pair = read_cbor(folder, "pair")
    digest, plan = payments()
    files, headers = pair["files"], pair["headers"]
    if pair["source"] != digest or set(headers) != set(MODES) or len(plan) != BLOCKS:
        raise ValueError("wrong payment archive or chain pair")
    stake = verify_configs(files, modes=MODES)
    for off, on in zip(headers["off"], headers["on"], strict=True):
        if len(on) - len(off) != 34:
            raise ValueError("unexpected header overhead")
    if dest is not None:
        dest.mkdir()
    keys = {}
    for mode in MODES:
        # Both chains must match exactly the same body lengths and hashes.
        args = files, plan, mode, headers[mode], stake
        keys[mode] = schedule_digest(*args)
        if dest is not None:
            restore(dest / mode, *args)
            if schedule(dest / mode) != keys[mode]:
                raise ValueError("restored chain changed")
    return keys


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    options = cli.add_mutually_exclusive_group()
    options.add_argument("--generate", type=Path, nargs=2, metavar=("CLI", "METER"))
    options.add_argument("--restore", type=Path)
    args = cli.parse_args()
    if args.generate:
        generate(args.folder.resolve(), *(x.resolve() for x in args.generate))
    else:
        print(inspect(args.folder, args.restore))
