"""Drive the ordered cold peers from a separate machine over existing SSH aliases."""

import argparse
from datetime import datetime, timezone
from pathlib import Path
import subprocess

from scheduled import read, sync_order, write


def sockets(output):
    # Keep addresses in memory on the controller only. ss prints counters
    # on a continuation line and omits bytes_retrans when the count is zero.
    result = {}
    for line in output.strip().splitlines():
        if line.split()[0].isdigit():
            endpoints = tuple(line.split()[-2:])
        else:
            fields = dict(t.split(":", 1) for t in line.split() if ":" in t)
            if "bytes_sent" in fields:
                result[endpoints] = (
                    int(fields["bytes_sent"]),
                    int(fields.get("bytes_retrans", 0)),
                )
    return result


def transfer(before, after):
    # Exactly one established SSH tunnel should carry a full chain. Fail
    # closed if the connection reset or another bulk transfer was in flight.
    bulk = []
    for key in after.keys() & before.keys():
        sent, retransmitted = (
            x - y for x, y in zip(after[key], before[key], strict=True)
        )
        if sent >= 8 * 1024**2:
            bulk.append(dict(sent=sent, retransmitted=retransmitted))
    if len(bulk) != 1 or not 0 <= bulk[0]["retransmitted"] <= bulk[0]["sent"]:
        raise ValueError("no unique source TCP stream")
    return bulk[0]


def run(config, output, source, near, far, route=None):
    def remote(site, command):
        return subprocess.run(
            ["ssh", "-F", config, site, command],
            timeout=360,
            capture_output=True,
            text=True,
        )

    def sample():
        result = remote(source, "ss -Htin state established '( sport = :22 )'")
        result.check_returncode()
        return sockets(result.stdout)

    attempts = read(output) if output.exists() else []
    finished = {r["index"] for r in attempts if r["outcome"] == "complete"}
    for index, (trial, role, mode) in enumerate(sync_order()):
        if index in finished or (route and route != role):
            continue
        name = f"{trial}-{role}-{mode}"
        while True:
            before = sample()
            start = datetime.now(timezone.utc).isoformat()
            record = dict(
                index=index, trial=trial, role=role, mode=mode, launchUtc=start
            )
            print(start, index, name, flush=True)
            result = remote(near if role == "near" else far, f"bash receive.sh {index}")
            if result.returncode:
                if (
                    "TimeoutError: peer failed to validate the source tip"
                    not in result.stderr
                ):
                    record.update(outcome="error", exitCode=result.returncode)
                    write(output, [*attempts, record])
                    raise RuntimeError(result.stderr.strip())
                record.update(outcome="timeout", timeoutSeconds=240)
            else:
                key, elapsed, _ = result.stdout.strip().splitlines()[-1].split()
                if key != name:
                    raise ValueError("unexpected peer")
                record.update(
                    outcome="complete",
                    elapsedUs=int(elapsed),
                    sourceTcp=transfer(before, sample()),
                )
            attempts.append(record)
            write(output, attempts)
            print(record["outcome"], record.get("elapsedUs"), flush=True)
            if record["outcome"] == "complete":
                break
            if sum(r["index"] == index for r in attempts) >= 2:
                raise TimeoutError("repeated peer timeout")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("config", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--route", choices=("near", "far"))
    for name in ("source", "near", "far"):
        cli.add_argument(name)
    run(**vars(cli.parse_args()))
