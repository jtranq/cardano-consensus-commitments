"""Replay retained trial blocks from genesis without the original ledger snapshots."""

import argparse
from pathlib import Path
import shutil
import tempfile

from cluster import CONTROL, MAGIC, node, ports, query, read
from measure import blocks, distribution
from scenarios import find_event


def replay(binary, cli, root):
    magic = read(root / "shelley-genesis.json")["networkMagic"]
    if magic not in (CONTROL, MAGIC):
        raise ValueError("expected a private devnet trial")
    src = root / "edge/db"
    key, header, *_ = max(blocks(src), key=lambda b: b[1][0])
    expected = distribution(read(root / "snapshots.json")["2"])
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        target = Path(tmp) / "db"
        for kind in ("immutable", "volatile"):
            shutil.copytree(src / kind, target / kind)
        shutil.copyfile(src / "protocolMagicId", target / "protocolMagicId")
        with node(binary, None, root, Path(tmp).name, ports(1)[0], []) as log:
            tip = query(cli, log, magic, "tip")
            snap = query(cli, log, magic, "stake-snapshot", "--all-stake-pools")
            if not find_event(log, "ReplayFromGenesis") or find_event(log, "InvalidBlock"):
                raise ValueError("expected a clean replay from genesis")
            if tip["hash"] != key or tip["block"] != header[0] or distribution(snap) != expected:
                raise ValueError("replay disagrees with the recorded tip or active stake")
            print(root.name, tip["block"] + 1, "blocks with matching tip and active stake")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("cli", type=Path)
    parser.add_argument("trials", type=Path, nargs="+")
    args = parser.parse_args()
    for trial in args.trials:
        replay(args.binary.resolve(), args.cli.resolve(), trial.resolve())
