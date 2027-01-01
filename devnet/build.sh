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
  if [[ $inspect == --library && $path != ledger ]]; then
    return
  fi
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
if [[ $inspect == --window && $mode != upstream-relay && $mode != lean-relay ]]; then
  echo "Window traces require upstream-relay or lean-relay" >&2
  exit 1
fi
meter_name=
if [[ $inspect == --library && $mode != primed-relay && $mode != ranges-relay && $mode != lean-relay ]]; then
  echo "Expected a matched allocation profile" >&2
  exit 1
fi
if [[ $mode == upstream-forge || $mode == integrated-forge ]]; then
  mode=${mode%-forge}
  meter_name=forge-meter
  checkout meter jtranq/ouroboros-consensus 644b70988e41f6ec03fc03487af5f25f8f7bd50a
elif [[ $mode == upstream-relay || $mode == primed-relay || $mode == trace-relay || $mode == ranges-relay || $mode == lean-relay ]]; then
  mode=${mode%-relay}
  meter_name=relay-meter
  checkout meter jtranq/ouroboros-consensus 2619fc23361330267c14e8897080c6cea93dd4a7
  if [[ $mode == trace ]]; then
    mode=relay-diagnostics
    checkout reward jtranq/cardano-ledger 1b9b2ad0b4ff6af299258bd370cfe0d0a25ba11d
  fi
fi
replay=false
if [[ $mode == fork-replay || $mode == encoding-* ]]; then
  replay=true
fi
checkout node IntersectMBO/cardano-node 206291115de9cc2c6661827e60748468062f421b
if [[ $mode == upstream ]]; then
  checkout ledger IntersectMBO/cardano-ledger 526942ec923cff341ade0560740e5f2834e582ee
elif [[ $mode == integrated || $mode == primed || $mode == relay-diagnostics ]]; then
  checkout ledger jtranq/cardano-ledger 434efbc57b86c71cf40f9a9a40245ee3a13b3a4f
elif [[ $mode == ranges ]]; then
  checkout ledger jtranq/cardano-ledger 74b76fb6313c48a79fd1a6f2940d4d8a0a49274e
elif [[ $mode == zero || $mode == resume || $mode == v2 ]]; then
  checkout ledger jtranq/cardano-ledger 3dda9d90611784ff3db012c375a184f548c2d898
elif [[ $mode == lean ]]; then
  checkout ledger jtranq/cardano-ledger 1ea0023867f39cb065daa8c77038aefff576539d
elif [[ $replay == true ]]; then
  checkout ledger jtranq/cardano-ledger 1b9b2ad0b4ff6af299258bd370cfe0d0a25ba11d
else
  checkout ledger jtranq/cardano-ledger 4d36cc26f1bd9542db73623119b2f80476ee0d35
fi
case $mode in
  upstream)
    checkout consensus IntersectMBO/ouroboros-consensus 88ae3dbc203891130b77247d9efd0f5606da1533
    ;;
  integrated)
    checkout consensus jtranq/ouroboros-consensus 24107227a664a68e50d61e3b8fb04f9f7fb6aa8a
    ;;
  primed)
    checkout consensus jtranq/ouroboros-consensus 45d93882bddb530de3a2d762a5adb809b63cbe81
    ;;
  resume|v2)
    checkout consensus jtranq/ouroboros-consensus 0321b5ae88ea871e315998efb657fd3ceed42585
    ;;
  zero)
    checkout consensus jtranq/ouroboros-consensus f92b616a34b2836c4b1fb121663a68400754fd48
    ;;
  ranges|lean)
    checkout consensus jtranq/ouroboros-consensus 66f6aaac24f1a6429d021df9703d3cccef602ae2
    ;;
  relay-diagnostics)
    checkout consensus jtranq/ouroboros-consensus 73c6d4ef99c85735213330c810847d4c2eae3a14
    ;;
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
opts=(--enable-optimization=1 --disable-benchmarks --disable-documentation
      --disable-library-profiling --disable-executable-profiling)
if [[ -n ${VRF_ARCHIVE:-} ]]; then
  opts+=("--ghc-option=-optl$VRF_ARCHIVE")
fi
if [[ $inspect == --library ]]; then
  # Use the relay crypto package version but build only the root library.
  sed '/^constraints:/,$d' "$here/cabal.project" >cabal.project.allocation
  printf 'packages: ledger/experimental/commitments\nconstraints: cardano-crypto-class == 2.6.0.1\n' >>cabal.project.allocation
  project=--project-file=cabal.project.allocation
  if [[ ${4:-} == --update-index ]]; then
    cabal update "$project"
  fi
  cabal test "$project" -j"${JOBS:-4}" "${opts[@]}" cardano-commitment-poc:commitment-tests
  compiler=(ghc -Wall -O2 -package cardano-commitment-poc)
  if [[ -n ${VRF_ARCHIVE:-} ]]; then
    compiler+=("-optl$VRF_ARCHIVE")
  fi
  programs=(Conformance Allocation)
  if [[ $mode == lean ]]; then
    programs+=(SiteTiming)
  fi
  for source in "${programs[@]}"; do
    cabal exec "$project" -- "${compiler[@]}" -outputdir "obj-$source" \
      -o "$source" "$here/../scripts/$source.hs"
  done
  V1_HASKELL="$PWD/Conformance" python3 "$here/../scripts/test_v1.py" -v
  exit 0
fi

build_node() {
  cabal build -j"${JOBS:-4}" exe:cardano-node "${opts[@]}"
  cp "$(cabal list-bin exe:cardano-node "${opts[@]}")" "$1"
  # Codec tests and the lifecycle checker use different Cabal projects
  # that overwrite the shared plan after the node has been linked.
  cp dist-newstyle/cache/plan.json "$1.plan.json"
  "./$1" --version
}

codec_tests() {
  cp cabal.project cabal.devtests
  cat >>cabal.devtests <<'END'
package cardano-protocol
  tests: True
package cardano-commitment-poc
  tests: True
END
  cabal test -j"${JOBS:-4}" --project-file=cabal.devtests "$@" \
    cardano-protocol:test:tests cardano-commitment-poc:commitment-tests \
    "${opts[@]}" --test-show-details=direct
}

build_lifecycle() {
  if [[ ! -e lifecycle ]]; then
    ln -s "$here/lifecycle" lifecycle
  fi
  [[ lifecycle -ef "$here/lifecycle" ]] || exit 1
  cp cabal.project cabal.candidate
  printf '\npackages: lifecycle\n' >>cabal.candidate
  if [[ $mode == v2 ]]; then
    printf 'package candidate-lifecycle\n  flags: +elections\n' >>cabal.candidate
  elif [[ $mode == resume ]]; then
    printf 'package candidate-lifecycle\n  flags: +zero-stake +resume\n' >>cabal.candidate
  elif [[ $mode == zero ]]; then
    printf 'package candidate-lifecycle\n  flags: +zero-stake\n' >>cabal.candidate
  fi
  cabal build -j"${JOBS:-4}" --project-file=cabal.candidate exe:check-lifecycle "${opts[@]}"
  cp "$(cabal list-bin --project-file=cabal.candidate exe:check-lifecycle "${opts[@]}")" check-lifecycle
  if [[ $mode == zero || $mode == resume ]]; then
    local compiler=(ghc -Wall -O2 -package cardano-commitment-poc)
    if [[ -n ${VRF_ARCHIVE:-} ]]; then
      compiler+=("-optl$VRF_ARCHIVE")
    fi
    cabal exec --project-file=cabal.candidate -- "${compiler[@]}" -outputdir obj-Conformance \
      -o Conformance "$here/../scripts/Conformance.hs"
    V1_HASKELL="$PWD/Conformance" ZERO_STAKE_HASKELL="$PWD/Conformance" \
      python3 "$here/../scripts/test_v1.py" -v
  fi
}

build_incompatible() {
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
}

# Both arms use the same node and package indexes. The integrated ledger
# supplies the codec and the library from one checkout.
if [[ $mode == upstream || $mode == integrated || $mode == primed || $mode == relay-diagnostics || $mode == ranges || $mode == lean || $mode == zero || $mode == resume || $mode == v2 ]]; then
  if [[ $mode == upstream ]]; then
    sed '/^  commitments$/d' "$here/cabal.project" >cabal.project
  else
    sed 's|^  commitments$|  ledger/experimental/commitments|' "$here/cabal.project" >cabal.project
  fi
  if [[ $mode == relay-diagnostics ]]; then
    printf '\npackages: reward/eras/shelley/impl\npackage cardano-ledger-shelley\n  flags: +reward-trace\n' >>cabal.project
  fi
  cabal update
  if [[ -n $meter_name ]]; then
    # Restore every overlay, including diagnostic probes, before leaving the build.
    files=(ouroboros-consensus-cardano/app/DBSynthesizer/Parsers.hs
           ouroboros-consensus-cardano/src/unstable-cardano-tools/Cardano/Tools/DBSynthesizer/{Forging,Run,Types}.hs)
    trap 'git -C consensus archive HEAD -- "${files[@]}" | tar -xf - -C consensus' EXIT
    git -C meter archive HEAD -- "${files[@]}" | tar -xf - -C consensus
    if [[ $inspect == --window ]]; then
      meter_name=window-meter
      git -C consensus apply "$here/../readiness/window-meter.patch"
      if [[ $mode == lean ]]; then
        files+=(ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Ledger/Ledger.hs)
        git -C consensus apply "$here/../readiness/window-ledger.patch"
      fi
    fi
    cabal build -j"${JOBS:-4}" exe:db-synthesizer "${opts[@]}"
    cp "$(cabal list-bin exe:db-synthesizer "${opts[@]}")" "$meter_name"
    exit 0
  fi
  if [[ $mode == v2 ]]; then
    module=ouroboros-consensus-cardano/src/shelley/Ouroboros/Consensus/Shelley/Ledger/Commitment.hs
    codec=libs/cardano-protocol/src/Cardano/Protocol/Praos/BlockHeader.hs
    files=("$module")
    restore_v2_sources() {
      git -C consensus restore -- "${files[@]}"
      git -C ledger restore -- "$codec" libs/cardano-protocol/test/Main.hs
    }
    trap restore_v2_sources EXIT
    git -C ledger apply --whitespace=error "$here/v2/ledger.patch"
    cp "$here/v2/Commitment.hs" "consensus/$module"
    build_node honest
    sha256sum "ledger/$codec" "consensus/$module" honest honest.plan.json >honest.inputs
    codec_tests
    build_lifecycle
    if [[ $inspect == --negative ]]; then
      # Sign the correct transaction and current roots but a false forecast.
      sed 's/"\\x01", future]/"\\x01", C.hashBytes future]/' "$here/v2/Commitment.hs" > "consensus/$module"
      if cmp -s "$here/v2/Commitment.hs" "consensus/$module"; then
        echo "Could not create the invalid forecast producer" >&2
        exit 1
      fi
      build_node incompatible
      # Negative fixture only. The validator must reject the extra field
      # even when a producer computes a well-formed digest in Babbage.
      sed -e 's/(ConwayEra, DijkstraEra, ShelleyBasedEra)/(BabbageEra, ConwayEra, DijkstraEra, ShelleyBasedEra)/' \
          -e 's/(typeRep era == typeRep (Proxy @ConwayEra)/(typeRep era == typeRep (Proxy @BabbageEra) || typeRep era == typeRep (Proxy @ConwayEra)/' \
          "$here/v2/Commitment.hs" > "consensus/$module"
      grep -q 'Proxy @BabbageEra' "consensus/$module"
      build_node early
      if [[ ${V2_LATE_CONTROLS:-false} == true ]]; then
        # Two private test producers. Keep empty blocks valid so the first
        # rejection in epoch two always names a block carrying transactions.
        for fault in missing incorrect; do
          if [[ $fault == missing ]]; then
            sed '/^  | otherwise = (Just root,/i\  | epoch == 2, not (null txs) = (Nothing, Nothing)' \
              "$here/v2/Commitment.hs" > "consensus/$module"
          else
            sed 's/"\\x01", future]/"\\x01", if epoch == 2 \&\& not (null txs) then C.hashBytes future else future]/' \
              "$here/v2/Commitment.hs" > "consensus/$module"
          fi
          grep -q 'epoch == 2.*not (null txs)' "consensus/$module"
          build_node "delayed-$fault"
        done
      fi
    fi
    if [[ $inspect == --negative || $inspect == --observer ]]; then
      # Instrument a separate analyser only after linking both node binaries.
      # Keep the on-chain activation rule and full validation path intact.
      tools=ouroboros-consensus-cardano/src/unstable-cardano-tools/Cardano/Tools/DBAnalyser
      files=("$module" "$tools"/{Analysis,HasAnalysis,Block/Cardano,Run}.hs)
      cp "$here/v2/Commitment.hs" "consensus/$module"
      git -C consensus apply "$here/../readiness/v2-replay.patch"
      if ! cabal build -j"${JOBS:-4}" exe:db-analyser "${opts[@]}" 2>&1 | tee observer-build.log; then
        if [[ ${GITHUB_ACTIONS:-} == true ]]; then
          printf '::error title=Replay analyser build::%s\n' "$(tail -n 50 observer-build.log | tr '\n' ' ')"
        fi
        exit 1
      fi
      cp "$(cabal list-bin exe:db-analyser "${opts[@]}")" v2-analyser
      cp dist-newstyle/cache/plan.json v2-analyser.plan.json
      sha256sum "ledger/$codec" "consensus/$module" v2-analyser v2-analyser.plan.json >v2-analyser.inputs
    fi
    exit 0
  fi
  build_node honest
  # Use the unchanged candidate sources before constructing the faulty producer.
  if [[ $mode == lean || $mode == zero || $mode == resume ]]; then
    codec_tests
    build_lifecycle
  fi
  if [[ $mode != upstream && $inspect == --negative ]]; then
    build_incompatible
  fi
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
cabal update
codec_tests --builddir=dist-check

if [[ $mode != validate-* && $replay == false ]]; then
  build_node honest
fi

if [[ $mode == schedule || $mode == compact || $mode == validate-* || $replay == true ]]; then
  cabal build -j"${JOBS:-4}" exe:db-synthesizer "${opts[@]}"
  cp "$(cabal list-bin exe:db-synthesizer "${opts[@]}")" scheduled
  exit 0
fi
build_incompatible
