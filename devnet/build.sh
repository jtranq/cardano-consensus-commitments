#!/usr/bin/env bash
# Build in a dedicated directory. The second binary is a negative test fixture.
set -euo pipefail
inspect=${3:-}
here=$(cd "$(dirname "$0")" && pwd)
work=${1:-"$here/../.work/header-test"}
mkdir -p "$work"
cd "$work"

checkout() {
  local path=$1 repo=$2 rev=$3
  if [[ $inspect == --print-revisions ]]; then
    printf '%s %s %s\n' "$path" "$repo" "$rev"
    return
  fi
  if [[ ! -e "$path" ]]; then
    git init -q "$path"
    git -C "$path" fetch --depth 1 "https://github.com/$repo.git" "$rev"
    git -C "$path" checkout --detach FETCH_HEAD
  fi
  if [[ $(git -C "$path" rev-parse HEAD) != "$rev" || -n $(git -C "$path" status --porcelain) ]]; then
    echo "Expected a clean checkout of $repo at $rev" >&2
    exit 1
  fi
}

mode=${2:-original}
replay=false
if [[ $mode == fork-replay || $mode == encoding-* ]]; then
  replay=true
fi
checkout node IntersectMBO/cardano-node 206291115de9cc2c6661827e60748468062f421b
if [[ $replay == true ]]; then
  checkout ledger jtranq/cardano-ledger 1b9b2ad0b4ff6af299258bd370cfe0d0a25ba11d
else
  checkout ledger jtranq/cardano-ledger 4d36cc26f1bd9542db73623119b2f80476ee0d35
fi
case $mode in
  original)
    checkout consensus jtranq/ouroboros-consensus b534566f5cb636fba9852e0e12ad8f34114e3585
    checkout pair jtranq/cardano-ledger ea75106906023027ca5a15cee87ac2d133967891
    ;;
  root-only)
    checkout consensus jtranq/ouroboros-consensus f0b2ba6905ef0bb30825745efe5f187d77b09e4a
    checkout pair jtranq/cardano-ledger a8b7fab0d7562ef4df1800e7222a1d5aa86bd1ee
    ;;
  precompute|trace)
    checkout consensus jtranq/ouroboros-consensus 190331c15fd401472fcbb68a40034fde99bc68dd
    checkout pair jtranq/cardano-ledger 241b6e53af5721e3bc0934fc19e558c5ea8ba688
    ;;
  schedule|compact|validate-original|validate-compact|fork-replay|encoding-base|encoding-new)
    case $mode in
      fork-replay|encoding-*) checkout consensus jtranq/ouroboros-consensus ffb274155a356fc5444ecaaccbe5dd15733a2637 ;;
      validate-*) checkout consensus jtranq/ouroboros-consensus 13d4c632864fe207f94de1d3dc4bac398cf03837 ;;
      *) checkout consensus jtranq/ouroboros-consensus 7a0b2e4e9ed71fe8735bd93f93911220ebabf558 ;;
    esac
    case $mode in
      encoding-new) checkout pair jtranq/cardano-ledger 83081d14e3631a340ffd3ec38cf5abdfe635134e ;;
      *compact|fork-replay|encoding-base) checkout pair jtranq/cardano-ledger ae4749768069cc88c9f10798fd8e04d6c91cdc58 ;;
      *) checkout pair jtranq/cardano-ledger 241b6e53af5721e3bc0934fc19e558c5ea8ba688 ;;
    esac
    ;;
  *) echo "Unknown private build mode" >&2; exit 1 ;;
esac

if [[ $inspect == --print-revisions ]]; then
  exit 0
fi
# The standalone v1 library predates the protocol package pinned by this node.
if [[ ! -e commitments ]]; then
  ln -s pair/experimental/commitments commitments
fi
[[ commitments -ef pair/experimental/commitments ]] || exit 1
cp "$here/cabal.project" cabal.project
if [[ $replay == true ]]; then
  printf '\npackages: ledger/eras/shelley/impl\npackage cardano-ledger-shelley\n  flags: +reward-trace\n' >>cabal.project
fi
if [[ $mode == encoding-* ]]; then
  printf '\npackage ouroboros-consensus\n  flags: -commitment-trace\n' >>cabal.project
elif [[ $mode == trace || $mode == fork-replay ]]; then
  printf '\npackage ouroboros-consensus\n  flags: +commitment-trace\n' >>cabal.project
fi
cp cabal.project cabal.devtests
cat >>cabal.devtests <<'END'
package cardano-protocol
  tests: True
package cardano-commitment-poc
  tests: True
END

opts=(--enable-optimization=1 --disable-benchmarks --disable-documentation
      --disable-library-profiling --disable-executable-profiling)
if [[ -n ${VRF_ARCHIVE:-} ]]; then
  opts+=("--ghc-option=-optl$VRF_ARCHIVE")
fi
cabal update
cabal test --builddir=dist-check -j"${JOBS:-4}" --project-file=cabal.devtests \
    cardano-protocol:test:tests cardano-commitment-poc:commitment-tests \
    "${opts[@]}" --test-show-details=direct

build_node() {
  cabal build -j"${JOBS:-4}" exe:cardano-node "${opts[@]}"
  cp "$(cabal list-bin exe:cardano-node "${opts[@]}")" "$1"
  "./$1" --version
}

if [[ $mode != validate-* && $replay == false ]]; then
  build_node honest
fi

if [[ $mode == schedule || $mode == compact || $mode == validate-* || $replay == true ]]; then
  cabal build -j"${JOBS:-4}" exe:db-synthesizer "${opts[@]}"
  cp "$(cabal list-bin exe:db-synthesizer "${opts[@]}")" scheduled
  exit 0
fi

# The negative producer signs a root for a different network while using the
# same genesis, KES and network handshake. Never add a node flag for this.
file=consensus/ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Ledger/Commitment.hs
backup=$(mktemp)
cp "$file" "$backup"
trap 'cp "$backup" "$file" && rm "$backup"' EXIT
sed 's/C.Context (fromIntegral magic) slot epoch/C.Context (fromIntegral magic + 1) slot epoch/' \
    "$backup" > "$file"
if cmp -s "$backup" "$file"; then
  echo "Could not create the incompatible fixture" >&2
  exit 1
fi
build_node incompatible
