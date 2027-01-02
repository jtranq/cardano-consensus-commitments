#!/usr/bin/env bash
# Use the versioned packages already built for the v2 producer. No node relink.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=$(cd "$1" && pwd)
python3 "$here/../forecast_cost.py" --sources "$work"
cd "$work"
cp cabal.project cabal.forecast
printf '\npackages: forecast-cost-source\n' >>cabal.forecast
opts=(--project-file=cabal.forecast --enable-optimization=1 --disable-benchmarks
      --disable-documentation --disable-library-profiling --disable-executable-profiling)
if [[ -n ${VRF_ARCHIVE:-} ]]; then
  opts+=("--ghc-option=-optl$VRF_ARCHIVE")
fi
cabal build -j"${JOBS:-4}" exe:forecast-cost "${opts[@]}"
cp "$(cabal list-bin exe:forecast-cost "${opts[@]}")" forecast-cost
cp dist-newstyle/cache/plan.json forecast-cost.plan.json
sha256sum forecast-cost forecast-cost.plan.json forecast-cost-source/*
