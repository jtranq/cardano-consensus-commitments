#!/usr/bin/env bash
# Use isolated checkouts so existing developers' cabal.project.local files are never touched.
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
work=${1:-"$root/.work"}
mkdir -p "$work"
cd "$work"
work=$PWD
ledger=4df1acf4d21a5e6cea92176bdcd04521ef3c4cfb
consensus=99d6c1cea40313237b0c44112fdc46fb60d07b2d

checkout() {
  local project=$1 revision=$2
  if [[ ! -d "$project" ]]; then
    git init -q "$project"
    git -C "$project" fetch --depth 1 "https://github.com/jtranq/$project.git" "$revision"
    git -C "$project" checkout --detach FETCH_HEAD
  fi
  if [[ $(git -C "$project" rev-parse HEAD) != "$revision" ]] || [[ -n $(git -C "$project" status --porcelain --untracked-files=no) ]]; then
    echo "Expected a clean checkout of $project at $revision" >&2
    exit 1
  fi
}

checkout cardano-ledger "$ledger"
checkout ouroboros-consensus "$consensus"
cd ouroboros-consensus
cat > cabal.project.commitments <<'PROJECT'
import: cabal.project
index-state:
  , hackage.haskell.org 2026-12-21T01:17:10Z
  , cardano-haskell-packages 2026-12-19T19:40:30Z
packages: ../cardano-ledger/experimental/commitments
package ouroboros-consensus
  flags: +commitment-bench
  tests: False
package cardano-commitment-poc
  tests: True
PROJECT

opts=(--project-file=cabal.project.commitments --disable-benchmarks --disable-documentation
      --disable-library-profiling --disable-executable-profiling --enable-optimization=1)
if [[ -n ${VRF_ARCHIVE:-} ]]; then
  opts+=("--ghc-option=-optl$VRF_ARCHIVE")
fi
cabal update --project-file=cabal.project.commitments
cabal build -j"${JOBS:-4}" "${opts[@]}" exe:db-analyser exe:commitment-index
for tool in db-analyser commitment-index; do
  ln -sf "$(cabal list-bin "${opts[@]}" "exe:$tool")" "$work/$tool"
done
cabal test -j"${JOBS:-4}" "${opts[@]}" cardano-commitment-poc:commitment-tests
