#!/usr/bin/env bash
# Use isolated checkouts so existing developers' cabal.project.local files are never touched.
set -euo pipefail
option=${3:-}

root=$(cd "$(dirname "$0")/.." && pwd)
work=${1:-"$root/.work"}
mkdir -p "$work"
cd "$work"
work=$PWD
ledger=4df1acf4d21a5e6cea92176bdcd04521ef3c4cfb
consensus=99d6c1cea40313237b0c44112fdc46fb60d07b2d
profile=${2:-original}
case "$profile" in
  original) ;;
  upstream-replay)
    ledger=
    consensus=c85b71d7e98c32fa95b4011a892ab910ffb4bb93
    ;;
  aggregate-replay)
    ledger=3dda9d90611784ff3db012c375a184f548c2d898
    consensus=4ab42fe05ef280dbdba01415d42d92fb2ff5c68f
    ;;
  lean-replay)
    ledger=1ea0023867f39cb065daa8c77038aefff576539d
    consensus=8fcd4f7715ef88dd921a7947e12b74096c64152d
    ;;
  updates)
    ledger=a375d8923e56546cf3e84c4f1dc19b35272509fd
    consensus=136c1d6a1373d41c01db97896c536a61914b2cee
    ;;
  storage)
    ledger=3ef3f4cdfd0f52208d2363b839cd540194f9f859
    consensus=0f2f84b03d215f72a69bce1e6c2a31d957f57e72
    ;;
  cloud-encoder|gc-trace|conformance)
    ledger=9c414333f2e89983ae17d399ba921d9fc4216f9a
    consensus=720ed9293cd3ebbc492c1de3488817c3ae55f910
    if [[ $profile == gc-trace ]]; then
      consensus=bd36227894aef623a5c8ff76690a540fc0081772
    fi
    ;;
  cloud)
    ledger=a8b7fab0d7562ef4df1800e7222a1d5aa86bd1ee
    consensus=d8de23fc89876306626142939ebb77d56ca8e942
    ;;
  root-only|encoding-base|encoding-new)
    case "$profile" in
      root-only) ledger=a8b7fab0d7562ef4df1800e7222a1d5aa86bd1ee ;;
      encoding-base) ledger=ae4749768069cc88c9f10798fd8e04d6c91cdc58 ;;
      encoding-new) ledger=83081d14e3631a340ffd3ec38cf5abdfe635134e ;;
    esac
    consensus=a43139976e67d25f3bfd546e3a8c8a13abc79b33
    ;;
  pair|pair-check|readiness)
    ledger=ea75106906023027ca5a15cee87ac2d133967891
    if [[ $profile == readiness ]]; then
      consensus=a43139976e67d25f3bfd546e3a8c8a13abc79b33
    elif [[ $profile == pair ]]; then
      consensus=c062c2ee68624a6302ebd224c1a244177267d5c0
    else
      consensus=b37109df4831b4841c149f1fedf0a296e5cc2faa
    fi
    ;;
  *) echo "Expected original, updates, storage, pair, pair-check, readiness, cloud, cloud-encoder, upstream-replay, lean-replay, aggregate-replay, gc-trace, conformance, root-only, encoding-base or encoding-new" >&2; exit 1 ;;
esac

checkout() {
  local project=${3:-$1} revision=$2 owner=jtranq
  if [[ $profile == upstream-replay ]]; then
    owner=IntersectMBO
  fi
  if [[ $option == --print-revisions ]]; then
    printf '%s %s %s\n' "$project" "$owner/$1" "$revision"
    return
  fi
  if [[ ! -d "$project" ]]; then
    git init -q "$project"
    git -C "$project" fetch --depth 1 "https://github.com/$owner/$1.git" "$revision"
    git -C "$project" checkout --detach FETCH_HEAD
  fi
  if [[ $(git -C "$project" rev-parse HEAD) != "$revision" ]] || [[ -n $(git -C "$project" status --porcelain --untracked-files=no) ]]; then
    echo "Expected a clean checkout of $project at $revision" >&2
    exit 1
  fi
}

if [[ -n $ledger ]]; then
  checkout cardano-ledger "$ledger"
fi
checkout ouroboros-consensus "$consensus"
if [[ $profile == updates ]]; then
  checkout cardano-ledger 857c0d77adedaa9fb4f44b39489dcc0b877b42f7 reference
fi
if [[ $option == --print-revisions ]]; then
  exit 0
fi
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
if [[ $profile == upstream-replay || $profile == lean-replay || $profile == aggregate-replay ]]; then
  if [[ $profile == upstream-replay ]]; then
    sed '/^packages:/,$d' cabal.project.commitments >cabal.project.stock
    printf 'package ouroboros-consensus\n  tests: False\n' >>cabal.project.stock
    mv cabal.project.stock cabal.project.commitments
  fi
  if [[ $option != --cached-index ]]; then
    cabal update --project-file=cabal.project.commitments
  fi
  cabal build -j"${JOBS:-4}" "${opts[@]}" exe:db-analyser
  ln -sf "$(cabal list-bin "${opts[@]}" exe:db-analyser)" "$work/db-analyser"
  if [[ $profile == lean-replay || $profile == aggregate-replay ]]; then
    cabal test -j"${JOBS:-4}" "${opts[@]}" cardano-commitment-poc:commitment-tests
  fi
  exit 0
fi
if [[ $profile == root-only || $profile == encoding-* || $profile == conformance ]]; then
  {
    sed -n '/^repository cardano-haskell-packages/,/^$/p' cabal.project
    sed -n '/^index-state:/,/^packages:/ { /^packages:/!p; }' cabal.project.commitments
    echo "packages: ../cardano-ledger/experimental/commitments"
    echo "constraints: cardano-crypto-class == 2.6.0.0"
  } > cabal.project.roots
  opts[0]=--project-file=cabal.project.roots
  # A fresh runner needs both Hackage and the Cardano package index.
  if [[ $profile != conformance || $option == --update-index ]]; then
    cabal update --project-file=cabal.project.roots
  fi
  if [[ $profile == conformance ]]; then
    cabal build -j"${JOBS:-4}" "${opts[@]}" lib:cardano-commitment-poc
    compiler=(ghc -Wall -O0 -outputdir "$work/adapter" -package cardano-commitment-poc)
    if [[ -n ${VRF_ARCHIVE:-} ]]; then
      compiler+=("-optl$VRF_ARCHIVE")
    fi
    cabal exec --project-file=cabal.project.roots -- "${compiler[@]}" \
      -o "$work/conformance" "$root/scripts/Conformance.hs"
    V1_HASKELL="$work/conformance" python3 "$root/scripts/test_v1.py" -v
    exit 0
  fi
  cabal build -j"${JOBS:-4}" "${opts[@]}" exe:commitment-pair
  cabal test -j"${JOBS:-4}" "${opts[@]}" cardano-commitment-poc:commitment-tests
  ln -sf "$(cabal list-bin "${opts[@]}" exe:commitment-pair)" "$work/commitment-pair"
  exit 0
fi
cabal update --project-file=cabal.project.commitments
bench=commitment-index
if [[ $profile == pair || $profile == pair-check || $profile == readiness || $profile == cloud || $profile == cloud-encoder || $profile == gc-trace ]]; then
  bench=commitment-pair
fi
cabal build -j"${JOBS:-4}" "${opts[@]}" exe:db-analyser "exe:$bench"
for tool in db-analyser "$bench"; do
  ln -sf "$(cabal list-bin "${opts[@]}" "exe:$tool")" "$work/$tool"
done
cabal test -j"${JOBS:-4}" "${opts[@]}" cardano-commitment-poc:commitment-tests

# Keep the isolated benchmarks on identical crypto and compiler versions.
# Only the trace producer needs the consensus dependency graph.
if [[ $profile == updates ]]; then
  for package in reference cardano-ledger; do
    project="cabal.project.$package"
    {
      sed -n '/^repository cardano-haskell-packages/,/^$/p' cabal.project
      sed -n '/^index-state:/,/^packages:/ { /^packages:/!p; }' cabal.project.commitments
      echo "packages: ../$package/experimental/commitments"
      echo "constraints: cardano-crypto-class == 2.6.0.0"
    } > "$project"
    isolated=(--project-file="$project" --builddir="dist-$package" --disable-documentation
              --disable-library-profiling --disable-executable-profiling)
    cabal build -j"${JOBS:-4}" "${isolated[@]}" exe:commitment-index
    ln -sf "$(cabal list-bin "${isolated[@]}" exe:commitment-index)" "$work/index-$package"
  done
fi
