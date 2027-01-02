"""Download one published Actions zip by ID. Retry publication delays, never a digest mismatch."""

import argparse
from hashlib import file_digest
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import time
from zipfile import ZipFile


def retrieve(repo, artifact, expected, target):
    """Publish the original ZIP only after its bytes match the upload receipt."""
    expected = expected.removeprefix("sha256:")
    if not re.fullmatch(r"[0-9a-f]{64}", expected) or not re.fullmatch(r"[1-9][0-9]*", artifact):
        raise ValueError("missing or invalid upload receipt")
    if target.exists():
        raise FileExistsError(target)
    with TemporaryDirectory(dir=target.parent) as tmp:
        path = Path(tmp) / "evidence.zip"
        for pause in (0, 5, 15, 30, 60):
            if pause:
                print("Retrying artifact", artifact, "after", pause, "seconds", flush=True)
                time.sleep(pause)
            with path.open("wb") as stream:
                result = subprocess.run(["gh", "api", f"repos/{repo}/actions/artifacts/{artifact}/zip"],
                                        stdout=stream, stderr=subprocess.PIPE)
            if result.returncode == 0:
                break
            # Do not print an error containing a signed storage URL.
            if not re.search(rb"HTTP (?:404|408|429|5[0-9]{2})\b", result.stderr):
                raise RuntimeError("artifact download failed for " + artifact)
        else:
            raise RuntimeError("artifact unavailable after retries: " + artifact)
        with path.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError("downloaded zip differs from upload receipt")
        path.rename(target)
    print("Verified artifact", artifact, expected, flush=True)


def restore(repo, artifact, expected, target):
    if target.exists():
        raise FileExistsError(target)
    with TemporaryDirectory(dir=target.parent) as tmp:
        path = Path(tmp) / "evidence.zip"
        retrieve(repo, artifact, expected, path)
        dest = Path(tmp) / "verified"
        with ZipFile(path) as source:
            names = source.namelist()
            if (not names or len(names) != len(set(names))
                    or any(Path(n).is_absolute() or ".." in Path(n).parts for n in names)):
                raise ValueError("unexpected archive members")
            source.extractall(dest)
        dest.rename(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact")
    parser.add_argument("digest")
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    restore(os.environ["GITHUB_REPOSITORY"], args.artifact, args.digest, args.target)
