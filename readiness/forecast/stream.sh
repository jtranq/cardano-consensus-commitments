#!/usr/bin/env bash
# Re-link only the experimental producer and lifecycle checker in a v2 build.
set -euo pipefail
repo=$(cd "$(dirname "$0")/../.." && pwd)
work=$(cd "$1" && pwd)
cd "$work"
bash "$repo/devnet/build.sh" "$work" v2 --print-revisions > stream.sources
while read -r directory source revision; do
  test "$(git -C "$directory" rev-parse HEAD)" = "$revision"
  test -z "$(git -C "$directory" status --porcelain)"
done <stream.sources
module=ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Ledger/Commitment.hs
codec=libs/cardano-protocol/src/Cardano/Protocol/Praos/BlockHeader.hs
restore_sources() {
  git -C ledger restore -- "$codec" libs/cardano-protocol/test/Main.hs
  git -C consensus restore -- "$module"
}
trap restore_sources EXIT
git -C ledger apply --whitespace=error "$repo/devnet/v2/ledger.patch"
cp "$repo/devnet/v2/Commitment.hs" "consensus/$module"
sha256sum -c honest.inputs
sha256sum honest honest.plan.json check-lifecycle >stream.original
sed 's|^  commitments$|  ledger/experimental/commitments|' "$repo/devnet/cabal.project" | cmp - cabal.project
git -C consensus apply --whitespace=error "$repo/upstream/forecast.patch"
opts=(--enable-optimization=1 --disable-benchmarks --disable-documentation
      --disable-library-profiling --disable-executable-profiling)
if [[ -n ${VRF_ARCHIVE:-} ]]; then
  opts+=("--ghc-option=-optl$VRF_ARCHIVE")
fi
cabal build -j"${JOBS:-4}" exe:cardano-node "${opts[@]}"
cp "$(cabal list-bin exe:cardano-node "${opts[@]}")" stream
cp dist-newstyle/cache/plan.json stream.plan.json
cmp honest.plan.json stream.plan.json
cabal build -j"${JOBS:-4}" --project-file=cabal.candidate exe:check-lifecycle "${opts[@]}"
cp "$(cabal list-bin --project-file=cabal.candidate exe:check-lifecycle "${opts[@]}")" stream-check
sha256sum -c stream.original
sha256sum "ledger/$codec" "consensus/$module" stream stream.plan.json stream-check | tee stream.inputs
if cmp -s honest stream || cmp -s check-lifecycle stream-check; then
  echo "Expected two distinct experimental executables" >&2
  exit 1
fi
