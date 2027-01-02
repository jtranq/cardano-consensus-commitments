#!/usr/bin/env bash
# Link a diagnostic copy from an existing dedicated build. Never replace honest.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=$(cd "$1" && pwd)
mode=$2
[[ $mode == v2 || $mode == upstream ]] || exit 2
target=clocked
if [[ ${3:-} == stream && $mode == v2 ]]; then
  target=stream-clocked
elif [[ $# != 2 ]]; then
  exit 2
fi
cd "$work"
bash "$here/../devnet/build.sh" "$work" "$mode" --print-revisions > clock.sources
while read -r directory repo revision; do
  test "$(git -C "$directory" rev-parse HEAD)" = "$revision"
  test -z "$(git -C "$directory" status --porcelain)"
done < clock.sources
test -x honest && test -s honest.plan.json
sha256sum honest honest.plan.json > clock.original
forge=ouroboros-consensus-diffusion/src/ouroboros-consensus-diffusion/Ouroboros/Consensus/NodeKernel/Forge.hs
apply=ouroboros-consensus/src/ouroboros-consensus/Ouroboros/Consensus/Storage/LedgerDB/Forker.hs
module=ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Ledger/Commitment.hs
codec=libs/cardano-protocol/src/Cardano/Protocol/Praos/BlockHeader.hs
restore_sources() {
  git -C consensus restore -- "$forge" "$apply"
  if [[ $mode == v2 ]]; then
    git -C ledger restore -- "$codec" libs/cardano-protocol/test/Main.hs
    git -C consensus restore -- "$module"
  fi
}
trap restore_sources EXIT
if [[ $mode == v2 ]]; then
  git -C ledger apply --whitespace=error "$here/../devnet/v2/ledger.patch"
  cp "$here/../devnet/v2/Commitment.hs" "consensus/$module"
  sha256sum -c honest.inputs
  if [[ $target == stream-clocked ]]; then
    git -C consensus apply --whitespace=error "$here/../upstream/forecast.patch"
    sha256sum -c stream.inputs
  fi
  sed 's|^  commitments$|  ledger/experimental/commitments|' "$here/../devnet/cabal.project" | cmp - cabal.project
else
  sed '/^  commitments$/d' "$here/../devnet/cabal.project" | cmp - cabal.project
fi
git -C consensus apply --whitespace=error "$here/node-clock.patch"
sha256sum "consensus/$forge" "consensus/$apply" > clock.sites
opts=(--enable-optimization=1 --disable-benchmarks --disable-documentation
      --disable-library-profiling --disable-executable-profiling)
if [[ -n ${VRF_ARCHIVE:-} ]]; then
  opts+=("--ghc-option=-optl$VRF_ARCHIVE")
fi
cabal build -j"${JOBS:-4}" exe:cardano-node "${opts[@]}"
cp "$(cabal list-bin exe:cardano-node "${opts[@]}")" "$target"
cp dist-newstyle/cache/plan.json "$target.plan.json"
sha256sum -c clock.original clock.sites
if cmp -s honest "$target"; then
  echo 'Clock overlay produced the original binary' >&2
  exit 1
fi
if [[ $mode == v2 ]]; then
  sha256sum "ledger/$codec" "consensus/$module" "consensus/$forge" "consensus/$apply" \
    "$target" "$target.plan.json" | tee "$target.inputs"
fi
