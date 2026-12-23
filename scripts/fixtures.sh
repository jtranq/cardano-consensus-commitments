#!/usr/bin/env bash
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
work=${1:-"$root/.work"}
mkdir -p "$work"/{downloads,config}
cd "$work"
if [[ -e db ]]; then
  echo 'Use a fresh directory. Refusing to overwrite an existing database.' >&2
  exit 1
fi

bucket=https://storage.googleapis.com/cdn.aggregator.release-mainnet.api.mithril.network/cardano-database
node=https://raw.githubusercontent.com/IntersectMBO/cardano-node/11.2.4/configuration/cardano
fetch() {
  if [[ ! -f "$1" ]]; then
    curl -fsSL --retry 5 --continue-at - --output "$1.part" "$2"
    mv "$1.part" "$1"
  fi
}

fetch downloads/ancillary.tar.zst "$bucket/ancillary/mainnet-e674-i9537.ancillary.tar.zst"
for n in {9535..9554}; do
  fetch "downloads/0$n.tar.zst" "$bucket/immutable/0$n.tar.zst"
done
for file in config checkpoints byron-genesis shelley-genesis alonzo-genesis conway-genesis; do
  fetch "config/mainnet-$file.json" "$node/mainnet-$file.json"
done
shasum -a 256 -c "$root/fixtures.sha256"

mkdir db
# The ancillary archive also contains an incomplete immutable chunk.
zstd -qdc downloads/ancillary.tar.zst | tar -xf - -C db ledger/205977556
for n in {9535..9554}; do
  zstd -qdc "downloads/0$n.tar.zst" | tar -xf - -C db
done
