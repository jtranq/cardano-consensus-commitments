"""Check both directions of the private v2 patches against complete Git trees."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import tarfile
from tempfile import TemporaryDirectory


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def require(ok, message):
    if not ok:
        raise ValueError(message)


def git(repo, *args, data=None, env=None):
    return subprocess.check_output(["git", "-C", repo, *args], env=env,
                                   input=data).decode().strip()


def pins(profile, tmp):
    rows = subprocess.check_output(["bash", ROOT / "devnet/build.sh", tmp, profile,
                                    "--print-revisions"], text=True)
    return {key: (name, revision) for key, name, revision in
            (row.split() for row in rows.splitlines())}


def upstream(tmp, pin):
    archive = tmp / "base.tar.gz"
    with archive.open("wb") as out:
        subprocess.run(["gh", "api", f"repos/{pin['upstream']}/tarball/{pin['base']}"],
                       check=True, stdout=out)
    with tarfile.open(archive) as source:
        source.extractall(tmp / "base", filter="data")
    repo, = (tmp / "base").iterdir()
    git(repo, "init", "-q")
    git(repo, "add", "-f", "--all")
    require(git(repo, "write-tree") == pin["baseTree"], "upstream archive tree mismatch")
    return repo


def verify(role, pin, tmp, build, export):
    patch = (HERE / (role + ".patch")).read_bytes()
    require(sha256(patch).hexdigest() == pin["sha256"], "patch checksum mismatch")
    if role == "ledger":
        overlay = (ROOT / "devnet/v2/ledger.patch").read_bytes()
        require(sha256(overlay).hexdigest() == pin["overlaySha256"], "codec overlay changed")
    repo = build / role if build else upstream(tmp, pin)
    # Keep the checkout, real index and object store unchanged even on failure.
    objects = tmp / "objects"
    objects.mkdir()
    existing = git(repo, "rev-parse", "--path-format=absolute", "--git-path", "objects")
    env = dict(os.environ, GIT_INDEX_FILE=str(tmp / "index"), GIT_OBJECT_DIRECTORY=str(objects),
               GIT_ALTERNATE_OBJECT_DIRECTORIES=existing)

    def run(*args, data=None):
        return git(repo, *args, env=env, data=data)

    def apply(reverse=False):
        flags = ["--reverse"] if reverse else []
        run("apply", "--cached", "--whitespace=error", *flags, "-", data=patch)
        target = pin["baseTree" if reverse else "candidateTree"]
        require(run("write-tree") == target, f"patched {role} tree mismatch")

    if build:
        require(run("rev-parse", "HEAD") == pin["reference"], "unexpected reference checkout")
        run("read-tree", "HEAD")
        require(run("write-tree") == pin["referenceTree"], "unexpected reference tree")
        if role == "consensus":
            blob = run("hash-object", "-w", "--stdin", data=(ROOT / "devnet/v2/Commitment.hs").read_bytes())
            run("update-index", "--cacheinfo", f"100644,{blob},{pin['overlay']}")
        else:
            run("apply", "--cached", "--whitespace=error", "-", data=overlay)
        require(run("write-tree") == pin["candidateTree"], "reference plus overlay differs")
        apply(reverse=True)
    else:
        run("read-tree", pin["baseTree"])
    apply()
    changed = run("diff", "--cached", "--name-only", pin["baseTree"]).splitlines()
    require(len(changed) == pin["changes"], "unexpected patch scope")
    if role == "consensus":
        expected = run("hash-object", "--stdin", data=(ROOT / "devnet/v2/Commitment.hs").read_bytes())
        require(run("rev-parse", ":" + pin["overlay"]) == expected, "v2 module differs")
        # Check the optional follow-up in isolation. Exports stay on the original tree.
        variant = json.loads((HERE / "forecast.json").read_bytes())
        extra = (HERE / "forecast.patch").read_bytes()
        require(variant["sourceTree"] == pin["candidateTree"]
                and sha256(extra).hexdigest() == variant["sha256"], "unexpected forecast patch")
        run("apply", "--cached", "--whitespace=error", "-", data=extra)
        require(run("write-tree") == variant["resultTree"]
                and run("diff", "--cached", "--name-only", pin["candidateTree"]) == pin["overlay"]
                and sha256((run("show", ":" + pin["overlay"]) + "\n").encode()).hexdigest()
                == variant["moduleSha256"], "different streaming module")
        run("apply", "--reverse", "--cached", "--whitespace=error", "-", data=extra)
        require(run("write-tree") == pin["candidateTree"], "failed to restore original candidate")
    else:
        run("apply", "--reverse", "--cached", "--whitespace=error", "-", data=overlay)
        require(run("write-tree") == pin["referenceTree"], "wrong pre-overlay ledger")
        run("apply", "--cached", "--whitespace=error", "-", data=overlay)
        require(run("write-tree") == pin["candidateTree"], "codec overlay differs")
    if export:
        run("checkout-index", "--all", "--prefix=" + str(export / role) + "/")
    apply(reverse=True)
    print(role, len(changed), pin["baseTree"], pin["candidateTree"], "round trip OK")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, help="use pinned v2 checkouts instead of GitHub CLI")
    parser.add_argument("--export", type=Path, help="write patched source to a new directory")
    args = parser.parse_args()
    output = args.export.resolve() if args.export else None
    if output:
        output.mkdir(parents=True)
    with TemporaryDirectory() as work:
        tmp = Path(work)
        base, reference = (pins(profile, tmp) for profile in ("upstream", "v2"))
        require(base["node"] == reference["node"], "unmatched node revisions")
        projects = json.loads((HERE / "manifest.json").read_text())["projects"]
        require(set(projects) == {"ledger", "consensus"}, "incomplete patch set")
        for role, pin in projects.items():
            require(base[role] == (pin["upstream"], pin["base"])
                    and reference[role][1] == pin["reference"], "different build revisions")
            folder = tmp / role
            folder.mkdir()
            verify(role, pin, folder, args.build, output)


if __name__ == "__main__":
    main()
