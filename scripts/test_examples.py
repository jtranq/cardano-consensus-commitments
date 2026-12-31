"""Execute the documented proof requests with only the Python standard library."""

from pathlib import Path
import re
import shlex
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


def examples(version="v1"):
    # Only pass arguments to the verifier. Never execute Markdown as a shell script.
    guide = (ROOT / "review/reproduction.md").read_text()
    for block in re.findall(r"^```sh\n(.*?)^```", guide, flags=re.M | re.S):
        for line in block.replace("\\\n", " ").splitlines():
            if line.startswith(f"python3 scripts/verify_{version}.py "):
                yield shlex.split(line)[2:]


def verify(args):
    return subprocess.run(
        [sys.executable, "-I", "-S", "scripts/verify_v1.py", *args],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=15,
    )


class ProofExamples(unittest.TestCase):
    def test_documented_requests(self):
        commands = list(examples())
        self.assertCountEqual(
            [args[0] for args in commands],
            [
                "specification/vectors/transaction.json",
                "specification/vectors/pool.json",
            ],
        )
        for args in commands:
            with self.subTest(proof=args[0]):
                result = verify(args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Verified inclusion", result.stdout)

    def test_changed_claims_fail(self):
        for args in examples():
            field = "--slot" if "--tx-id" in args else "--amount"
            with self.subTest(proof=args[0], field=field):
                position = args.index(field) + 1
                args[position] = str(int(args[position]) - 1)
                result = verify(args)
                self.assertEqual(result.returncode, 1)
                self.assertIn("Rejected opening", result.stderr)

    def test_election_examples(self):
        commands = list(examples("v2"))
        self.assertCountEqual(
            [args[0] for args in commands],
            ["results/readiness/v2/transaction.json", "results/readiness/v2/pool.json"],
        )
        for args in commands:

            def check():
                return subprocess.run(
                    [sys.executable, "-E", "-S", "scripts/verify_v2.py", *args],
                    cwd=ROOT,
                    text=True,
                    capture_output=True,
                    timeout=15,
                )

            with self.subTest(proof=args[0]):
                result = check()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(
                    "2520001/7200001" if "pool" in args else "Verified transaction", result.stdout
                )
                field = "--target-epoch" if "pool" in args else "--index"
                args[args.index(field) + 1] = "1"
                self.assertEqual(check().returncode, 1)
