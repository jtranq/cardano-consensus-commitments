#!/usr/bin/env bash
# Run on the controller with an SSH alias for the disposable replay host.
set -euo pipefail
if [[ $# -ne 4 || ! $1 =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ || ! $2 =~ ^/[A-Za-z0-9._/-]+$ || ! $4 =~ ^[0-9]+$ ]]; then
  echo "usage: bash readiness/pull_checkpoints.sh SSH_ALIAS REMOTE_OUTPUT DESTINATION UNIX_DEADLINE" >&2
  exit 2
fi
host=$1
remote=$2
destination=$3
deadline=$4
here=$(cd "$(dirname "$0")" && pwd)
options=(-o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=10
         -o ServerAliveInterval=15 -o ServerAliveCountMax=3)
if [[ -n ${SSH_CONFIG:-} ]]; then
  options+=(-F "$SSH_CONFIG")
fi
mkdir -p "$destination"
destination=$(cd "$destination" && pwd)
for n in {1..8}; do
  target="$destination/$n"
  while [[ ! -d $target ]]; do
    if (( $(date +%s) >= deadline )); then
      echo "Deadline reached before checkpoint $n" >&2
      exit 1
    fi
    path="$remote/checkpoints/$n"
    if ssh "${options[@]}" "$host" "test -f $path/SHA256SUMS"; then
      stage=$(mktemp -d "$destination/.transfer.XXXXXXXX")
      if scp -qr "${options[@]}" "$host:$path" "$stage/"; then
        mv "$stage/$n" "$target"
        rmdir "$stage"
        break
      fi
      echo "Transfer interrupted. Partial files kept in $stage" >&2
    fi
    sleep 30
  done
  python3 "$here/aggregate_replay.py" "$target" --checkpoint
done
