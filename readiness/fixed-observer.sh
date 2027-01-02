#!/usr/bin/env bash
# Both the original clock calibration and the streaming trial linked from
# the post-analyser Cabal tree. Preserve it for the second build.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=$(cd "$1" && pwd)
cd "$work"
test -s honest.inputs && test -s v2-analyser.inputs && test -d dist-newstyle
tmp=$(mktemp -d "$work/observer.XXXXXXXX")
cp -a --reflink=auto dist-newstyle "$tmp/copy"
restore() {
  mv dist-newstyle "$tmp/used" && mv "$tmp/copy" dist-newstyle && rm -rf "$tmp"
}
trap restore EXIT
bash "$here/node-clock.sh" "$work" v2
python3 - "$here/../results/qualification/clocks/summary.json" <<'PY' | sha256sum -c -
import json, sys
with open(sys.argv[1]) as f:
    pin = json.load(f)["builds"]["candidate-clocked"]
print(pin["binary"], " clocked")
print(pin["plan"], " clocked.plan.json")
PY
