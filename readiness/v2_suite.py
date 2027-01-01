"""Bind one private v2 suite to its tools and recheck the retained public evidence."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path

from election_trial import check_network, require
from check_independent import signed
from election_fork import identity, recheck as fork_record
from linux_trial import digest
from long_sync import read_cbor
from native_history import CORPUS, RESULT
from v2_network import recheck as relay_record
from v2_replay import ROOT, PIN


def tools(build, cli, stock):
    # Called on both sides of the entire suite, including the negative controls.
    return dict(build=identity(build), cli=digest(cli), stock=digest(stock),
                incompatible=digest(build / "incompatible"))


def evidence(folder, binaries, build=None):
    require(digest(ROOT / "devnet/v2/Commitment.hs") == PIN, "different commitment code")
    fork = folder / "fork"
    relays = folder / "relays"
    archive = read_cbor(folder, "network")
    network, _ = check_network(archive)
    independent = signed(archive)
    branches = fork_record(fork, build)
    relay = relay_record(relays)
    require(binaries["build"] == branches["build"]
            and binaries["build"]["candidate"] == relay["candidate"]
            and binaries["cli"] == branches["cli"] == relay["cli"], "mixed private results")
    return dict(source=PIN, observer=digest(ROOT / "readiness/v2-replay.patch"),
                samples=digest(CORPUS), claims=digest(RESULT), tools=binaries,
                signed=digest(folder / "network.cbor.gz"), network=network,
                independent=independent, fork=digest(fork / "summary.json"),
                relays=digest(relays / "summary.json"))


def retain(folder, before, build, cli, stock):
    require(before == tools(build, cli, stock), "tools changed during private suite")
    report = evidence(folder, before, build)
    path = folder / "suite.json"
    with path.open("x") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")
    pin = digest(path)
    print("Private suite SHA-256", pin, flush=True)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print("::notice title=V2 private suite SHA-256::" + pin, flush=True)


def verify(folder, pin, local=None):
    raw = (folder / "suite.json").read_bytes()
    require(sha256(raw).hexdigest() == pin, "different private suite")
    report = json.loads(raw)
    if local is not None:
        require(tools(*local) == report["tools"], "different local tools")
    actual = evidence(folder, report["tools"], local[0] if local else None)
    require(report == actual, "changed private evidence")
    return actual


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("pin", help="independently retained SHA-256 of suite.json")
    parser.add_argument("--tools", nargs=3, type=Path, metavar=("BUILD", "CLI", "STOCK"))
    args = parser.parse_args()
    result = verify(args.folder, args.pin, args.tools)
    print("Checked private evidence. Local executable comparison", bool(args.tools))
    print(json.dumps(result, indent=2))
