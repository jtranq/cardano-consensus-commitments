#!/usr/bin/env bash
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
work=${1:-"$root/.work"}
mkdir -p "$work"/{downloads,config}
cd "$work"
if [[ -e db || -e check ]]; then
  echo 'Use a fresh directory. Refusing to overwrite an existing database.' >&2
  exit 1
fi

bucket=https://storage.googleapis.com/cdn.aggregator.release-mainnet.api.mithril.network/cardano-database
node=https://raw.githubusercontent.com/IntersectMBO/cardano-node
fetch() {
  if [[ ! -f "$1" ]]; then
    curl -fsSL --retry 5 --continue-at - --output "$1.part" "$2"
    mv "$1.part" "$1"
  fi
}

manifest=fixtures.sha256
chunks=({9535..9554})
case "${2:-original}" in
  original) ;;
  pair)
    manifest=pair.sha256
    mkdir -p config-11.1
    chunks=({9498..9548})
    fetch downloads/start.tar.zst "$bucket/ancillary/mainnet-e672-i9502.ancillary.tar.zst"
    ;;
  *) echo "Expected original or pair" >&2; exit 1 ;;
esac
fetch downloads/ancillary.tar.zst "$bucket/ancillary/mainnet-e674-i9537.ancillary.tar.zst"
for n in "${chunks[@]}"; do
  fetch "downloads/0$n.tar.zst" "$bucket/immutable/0$n.tar.zst"
done
for file in config checkpoints byron-genesis shelley-genesis alonzo-genesis conway-genesis; do
  fetch "config/mainnet-$file.json" "$node/11.2.4/configuration/cardano/mainnet-$file.json"
  if [[ $manifest == pair.sha256 ]]; then
    fetch "config-11.1/mainnet-$file.json" "$node/11.1.0/configuration/cardano/mainnet-$file.json"
  fi
done
shasum -a 256 -c "$root/$manifest"

mkdir db
# The ancillary archive also contains an incomplete immutable chunk.
later=db
if [[ $manifest == pair.sha256 ]]; then
  mkdir -p check/db
  later=check/db
  zstd -qdc downloads/start.tar.zst | tar -xf - -C db ledger/205199980
fi
zstd -qdc downloads/ancillary.tar.zst | tar -xf - -C "$later" ledger/205977556
for n in "${chunks[@]}"; do
  zstd -qdc "downloads/0$n.tar.zst" | tar -xf - -C db
done

if [[ $manifest == pair.sha256 ]]; then
  cp -R config check/
  cp -R db/immutable check/db/
fi
