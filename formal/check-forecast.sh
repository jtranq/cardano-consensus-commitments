#!/usr/bin/env bash
# Keep all Coq build products and deliberate mutations outside the checkout.
set -euo pipefail
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cp "$(dirname "$0")/Forecast.v" "$work"
cd "$work"
coqc --version
coqc -q Forecast.v | tee assumptions.log
grep -Fxq 'Closed under the global context' assumptions.log
coqchk -silent Forecast

# Ensure both edits reach the intended proof obligation.
sed 's/push (Nat.div2 n) (pair l right) more/push (Nat.div2 n) (pair right l) more/' Forecast.v > Swapped.v
sed '/^  | rest => rest$/i\  | [x] => [pair x x]' Forecast.v > Doubled.v
for variant in Swapped Doubled; do
  if coqc -q "$variant.v" > "$variant.log" 2>&1 || ! grep -Fq 'Unable to unify' "$variant.log"; then
    cat "$variant.log"
    echo "Expected $variant to fail with a different tree" >&2
    exit 1
  fi
  grep -F 'Unable to unify' "$variant.log"
done
