"""Check the review snapshot locally or reprocess a named evidence record."""

import argparse
from hashlib import file_digest
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "review/manifest.json"
SUMS = ROOT / "review/SHA256SUMS"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def local(path, base=ROOT):
    target = (base / path).resolve()
    require(target.is_relative_to(ROOT) and target.is_file(), f"missing or external file {path}")
    return target


def digest(path):
    with path.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


def checksums(index):
    seen = set()
    for line in index.read_text().splitlines():
        expected, name = line.split(maxsplit=1)
        path = local(name, index.parent)
        require(
            path not in seen and digest(path) == expected, f"duplicate or changed artifact {name}"
        )
        seen.add(path)
    require(seen, f"empty checksum list {index.name}")
    return seen


def anchors(path):
    targets = set()
    for title in re.findall(r"^#{1,6} (.+)$", path.read_text(), re.M):
        key = re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-")
        number = 0
        slug = key
        while slug in targets:
            number += 1
            slug = f"{key}-{number}"
        targets.add(slug)
    return targets


def links(document):
    body = re.sub(r"\x60\x60\x60.*?\x60\x60\x60", "", document.read_text(), flags=re.S)
    for link in re.findall(r"\]\(([^)]+)\)", body):
        if link.startswith("https://"):
            continue
        path, _, section = unquote(link).partition("#")
        target = (document.parent / path).resolve() if path else document
        require(target.is_relative_to(ROOT) and target.exists(), f"missing target {link}")
        if section:
            require(section in anchors(target), f"broken section in {document.name} {link}")


def check_scenarios(directory):
    data = json.loads((directory / "scenarios.json").read_bytes())
    for mode, size in [("missing", 10), ("wrong", 11)]:
        item = data[mode]
        require(
            item["error"] == "InvalidCommitment"
            and item["adopted"] == 0
            and item["rejectedHeight"] == 0
            and re.fullmatch("[0-9a-f]{64}", item["expected"])
            and (mode == "missing" or re.fullmatch("[0-9a-f]{64}", item["supplied"] or ""))
            and item["fields"] == size
            and item["expected"] != item["supplied"]
            and (item["supplied"] is None) == (mode == "missing"),
            f"rejection mismatch {mode}",
        )
    restart, fork = data["restart"], data["fork"]
    require(
        restart["replayFromSnapshot"] and restart["after"] > restart["before"], "restart failed"
    )
    require(
        fork["switched"]
        and fork["commonSlot"] < fork["boundary"] <= fork["beforeSlot"]
        and fork["boundary"] <= fork["afterSlot"]
        and 0 < fork["rolledBack"] <= 40,
        "boundary rollback missing",
    )
    branches = json.loads((directory / "divergence.json").read_bytes())
    require(len(branches) == 3, "missing fork trial")
    for branch in branches:
        require(
            branch["activeStakeDifference"] == 100_000_000
            and branch["matchedAfterRestart"]
            and 0 < branch["rollbackBlocks"] <= 120
            and branch["commonSlot"] < branch["epochLength"]
            and min(branch["discarded"]["slot"], branch["recovered"]["slot"])
            >= 2 * branch["epochLength"]
            and branch["discarded"]["block"] < branch["recovered"]["block"]
            and branch["discardedStakeRoot"] != branch["recoveredStakeRoot"]
            and branch["discarded"]["hash"] != branch["recovered"]["hash"],
            "stake-changing fork failed",
        )
    return fork["rolledBack"], [r["rollbackBlocks"] for r in branches]


def recovery():
    folder = ROOT / "results/readiness"
    require(check_scenarios(folder / "validation") == (19, [68, 71, 64]), "changed fork depths")
    check_scenarios(folder / "integrated")
    check_scenarios(folder / "primed")
    check_scenarios(folder / "candidate")


def check_pins(m, name, script):
    roles = {
        "node": "node",
        "ledger": "codec",
        "pair": "library",
        "consensus": "privateConsensus",
        "meter": "relayMeter" if name.endswith("-relay") else "forgeMeter",
        "reward": "rewardTrace",
        "cardano-ledger": "library",
        "ouroboros-consensus": "replayConsensus",
    }
    with TemporaryDirectory() as temp:
        output = subprocess.check_output(
            ["bash", script, temp, name, "--print-revisions"], cwd=ROOT, text=True
        )
    found = {}
    for line in output.splitlines():
        path, repo, revision = line.split()
        role = roles[path]
        source = m["sources"][role]
        expected = source["repo"]
        if name in ("upstream", "upstream-forge", "upstream-relay", "upstream-replay") and path != "meter":
            expected = "IntersectMBO/" + expected.split("/")[1]
            require(revision == source["baseline"], f"modified control {path}")
        require(expected == repo and role not in found, f"wrong source {name}")
        found[role] = revision
    require(found == m["profiles"][name]["revisions"], f"source pin mismatch for {name}")


def check_manifest(m, covered):
    require(
        m["format"] == "cardano-commitments/v1" and m["status"] == "experimental", "wrong format"
    )
    require(
        local(m["specification"]) in covered and local(m["schema"]) in covered,
        "untracked specification",
    )
    for name, profile in m["profiles"].items():
        revs = profile["revisions"]
        private = "privateConsensus" in revs
        script = "devnet/build.sh" if private else "scripts/build.sh"
        required = (
            {"node", "library", "codec", "privateConsensus"}
            if private
            else {"library", "replayConsensus"}
        )
        if name in ("upstream", "integrated", "primed", "lean", "zero", "resume", "v2"):
            required = {"node", "codec", "privateConsensus"}
        if name == "upstream-replay":
            required = {"replayConsensus"}
        if name == "lean":
            measured = m["profiles"]["lean-relay"]["revisions"]
            require(
                revs == {k: v for k, v in measured.items() if k != "relayMeter"},
                "full node and optimized relay use different sources",
            )
        if name == "v2":
            require(
                revs == m["profiles"]["resume"]["revisions"]
                and profile["overlay"] == "devnet/v2/Commitment.hs"
                and local(profile["overlay"]) in covered
                and m["v2"]["format"] == "cardano-commitments/v2"
                and m["v2"]["tag"] == "v1-frozen"
                and m["v2"]["baseline"] == "4fcfcb69af146360c1b6c598138d836640c0a5ec"
                and local(m["v2"]["specification"]) in covered,
                "wrong election sources or frozen baseline",
            )
        if name == "resume":
            zero = m["profiles"]["zero"]["revisions"]
            require(
                all(revs.get(k) == zero[k] for k in ("node", "codec"))
                and revs["codec"] == m["profiles"]["aggregate-replay"]["revisions"]["library"]
                and revs["privateConsensus"] != zero["privateConsensus"],
                "unmatched recovery and aggregate replay profiles",
            )
        if name == "lean-replay":
            require(revs["library"] == m["profiles"]["lean-relay"]["revisions"]["codec"],
                    "historical replay uses a different library")
        if name == "primed":
            previous = m["profiles"]["integrated"]["revisions"]
            require(
                all(revs.get(k) == previous[k] for k in ("node", "codec"))
                and revs.get("privateConsensus") != previous["privateConsensus"],
                "only the consensus revision may change in the priming comparison",
            )
        if name.endswith("-relay"):
            required = {"node", "codec", "privateConsensus", "relayMeter"}
            control = m["profiles"]["upstream-relay"]["revisions"]
            base = m["profiles"]["upstream" if name == "upstream-relay" else "primed"]["revisions"]
            common = ("node", "codec", "privateConsensus")
            if name in ("ranges-relay", "lean-relay"):
                common = ("node",)
                initial = m["profiles"]["ranges-relay"]["revisions"]
                final = m["profiles"]["lean-relay"]["revisions"]
                require(
                    initial["privateConsensus"] == final["privateConsensus"] != base["privateConsensus"]
                    and len({initial["codec"], final["codec"], base["codec"]}) == 3,
                    "mismatched allocation profiles",
                )
            if name == "trace-relay":
                required.add("rewardTrace")
                common = ("node", "codec")
                require(
                    revs.get("rewardTrace") == m["profiles"]["encoding-new"]["revisions"]["codec"]
                    and revs.get("privateConsensus") != base["privateConsensus"],
                    "wrong diagnostic builds",
                )
            require(
                all(revs.get(k) == base[k] for k in common)
                and revs.get("relayMeter") == control["relayMeter"],
                f"unmatched validation build {name}",
            )
        if name in ("upstream-forge", "integrated-forge"):
            required = {"node", "codec", "privateConsensus", "forgeMeter"}
            base = m["profiles"][name.removesuffix("-forge")]["revisions"]
            require(
                all(revs.get(k) == v for k,v in base.items())
                and revs.get("forgeMeter") == m["profiles"]["upstream-forge"]["revisions"]["forgeMeter"],
                f"unmatched forging build {name}",
            )
        require(
            revs.keys() == required
            and profile["build"] == f'bash {script} "$PWD/.work/review-build/{name}" {name}',
            f"invalid build definition {name}",
        )
        require(local(script) in covered, f"unknown build {name}")
        check_pins(m, name, script)
        for role, revision in revs.items():
            baseline = m["sources"][role]["baseline"]
            require(
                all(re.fullmatch("[0-9a-f]{40}", r) for r in (baseline, revision)),
                f"unknown {role} revision for {name}",
            )
    for name, record in m["evidence"].items():
        require(
            record["profiles"] and set(record["profiles"]) <= m["profiles"].keys(),
            f"missing profile {name}",
        )
        require(
            record["status"] in ("demonstrated", "threshold missed", "incomplete", "not measured")
            and record["limitation"]
            and local(record["artifact"]) in covered,
            f"unverified record {name}",
        )
        if name == "vectors":
            require(
                record["verify"] == m["profiles"]["conformance"]["build"],
                "wrong conformance build",
            )
            continue
        command = shlex.split(record["verify"])
        require(
            command[0] == "python3"
            and local(command[1]) in covered
            and command[1].endswith(".py"),
            f"wrong checker for {name}",
        )
        for arg in command[2:]:
            if arg.startswith("results/"):
                require((ROOT / arg).exists(), f"missing input {arg}")


def run(*args):
    subprocess.run(args, cwd=ROOT, check=True)


def recheck(m, names):
    done = set()
    for name in names:
        command = m["evidence"][name]["verify"]
        if command in done:
            continue
        done.add(command)
        print(f"Checking {name}", flush=True)
        if name == "vectors":
            run(
                "bash",
                "scripts/build.sh",
                str(ROOT / ".work/review-build/conformance"),
                "conformance",
            )
        elif name in ("recovery", "rejection", "integrated-recovery", "primed-recovery"):
            recovery()
        else:
            run(sys.executable, *shlex.split(command)[1:])


def main():
    m = json.loads(INDEX.read_bytes())
    cli = argparse.ArgumentParser(
        description=__doc__,
        epilog=(
            "The snapshot check needs Bash and Python 3.11+ only. "
            "Use requirements.txt for archived reports. "
            "Only --evidence vectors builds Haskell. "
            "See specification/v1.md for native dependencies."
        ),
    )
    modes = cli.add_mutually_exclusive_group()
    modes.add_argument(
        "--evidence",
        choices=m["evidence"],
        help="check one record (vectors compiles the native library with GHC and Cabal)",
    )
    modes.add_argument(
        "--archives",
        action="store_true",
        help="recompute the stored evidence without compiling Haskell",
    )
    modes.add_argument(
        "--recovery",
        action="store_true",
        help="check the retained recovery records with the snapshot",
    )
    args = cli.parse_args()
    covered = checksums(SUMS)
    require(INDEX in covered, "untracked manifest")
    for index in sorted(covered):
        if index.name == "SHA256SUMS":
            covered.update(checksums(index))
    check_manifest(m, covered)
    for doc in ("README.md", "specification/v1.md", m["v2"]["specification"], "results/benchmarks.md"):
        links(local(doc))
    for guide in sorted((ROOT / "review").glob("*.md")):
        links(guide)
    recovery()
    run(sys.executable, "scripts/review_figures.py", "--check")
    print(f"Checked {len(covered)} files, local links, recovery records and figures.", flush=True)
    if args.evidence:
        recheck(m, [args.evidence])
    if args.archives:
        recheck(m, [k for k in m["evidence"] if k != "vectors"])


if __name__ == "__main__":
    main()
