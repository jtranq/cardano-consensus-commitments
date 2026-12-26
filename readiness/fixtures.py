"""Fetch public inputs for the 640–669 Conway replay into a disposable directory."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import file_digest
from pathlib import Path
import shutil
import subprocess
import tarfile
import time

import zstandard

from archive import FIRST, END, first_chunk, unpack
from replay_mainnet import INITIAL, START

MANIFEST = Path(__file__).with_name("inputs.sha256")
CLOUD = "https://storage.googleapis.com/cdn.aggregator.release-mainnet.api.mithril.network/cardano-database/immutable"
AMARU = "https://pub-b844360df4774bb092a2bb2043b888e5.r2.dev/mainnet"
NODE = "https://raw.githubusercontent.com/IntersectMBO/cardano-node/11.1.0/configuration/cardano"
STAKE = "https://aggregator.release-mainnet.api.mithril.network/aggregator/artifact/cardano-stake-distribution/epoch"
POINT = f"{START}.{INITIAL}"


def fetch(url, path, expected=None):
    path.parent.mkdir(exist_ok=True, parents=True)
    part = path.with_suffix(path.suffix + ".part")
    if not path.exists():
        subprocess.run(
            [
                "curl",
                "-fsSL",
                "--retry",
                "5",
                "--continue-at",
                "-",
                "--output",
                part,
                url,
            ],
            check=True,
        )
    source = path if path.exists() else part
    if expected is not None:
        with source.open("rb") as f:
            if file_digest(f, "sha256").hexdigest() != expected:
                raise ValueError(f"wrong digest for {source}")
    if source != path:
        part.rename(path)


def ledger(work, point=POINT):
    dest = work / "full/db/ledger" / point.split(".")[0]
    dest.mkdir(parents=True, exist_ok=False)
    # Amaru stores the node's in-memory table file under tables/tvar.
    files = {"meta": "meta", "state": "state", "tables/tvar": "tables"}
    with (
        zstandard.open(work / "start.tar.zst") as stream,
        tarfile.open(fileobj=stream, mode="r|") as tar,
    ):
        for member in tar:
            key = member.name.removeprefix(point + "/")
            if member.name.startswith(point + "/") and member.isfile() and key in files:
                with (dest / files.pop(key)).open("xb") as out:
                    shutil.copyfileobj(tar.extractfile(member), out)
    if files:
        raise ValueError(f"incomplete checkpoint, missing {files}")


def references(work, first, end):
    for e in range(first, end):
        fetch(
            f"https://api.koios.rest/api/v1/epoch_info?_epoch_no={e}",
            work / f"epoch/{e}.json",
        )
        # Mithril labels the mark snapshot by the epoch in which its
        # transactions were made. Praos uses the weights two epochs later.
        fetch(f"{STAKE}/{e - 2}", work / f"stake/{e - 2}.json")
        time.sleep(1)


def prepare(work, jobs, *, first=FIRST, end=END, point=POINT, snapshot_hash=None):
    entries = {}
    for line in MANIFEST.read_text().splitlines():
        digest, name = line.split()
        entries[name] = digest

    def chunk(n):
        name = f"{n:05}.tar.zst"
        key = f"downloads/{name}"
        fetch(f"{CLOUD}/{name}", work / key, entries[key])

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        refs = pool.submit(references, work, first, end)
        list(pool.map(chunk, range(first_chunk(first) - 4, first_chunk(end))))
        refs.result()
    for name, digest in entries.items():
        if name.startswith("config-11.1/"):
            fetch(f"{NODE}/{Path(name).name}", work / "full" / name, digest)
    fetch(
        f"{AMARU}/{point}.tar.zst",
        work / "start.tar.zst",
        snapshot_hash or entries["start.tar.zst"],
    )
    if (work / "full/db").exists():
        raise FileExistsError("use a fresh work directory for the database")
    ledger(work, point)
    db = work / "full/db/immutable"
    db.mkdir()
    # The node also opens a short prefix before the first measured block.
    for n in range(first_chunk(first) - 4, first_chunk(first)):
        for suffix, data in unpack(work / f"downloads/{n:05}.tar.zst", n).items():
            (db / f"{n:05}.{suffix}").write_bytes(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    prepare(args.work, args.jobs)
