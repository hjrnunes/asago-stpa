#!/bin/bash
# Mutation gate: mutates the critical modules with mutmut, then fails when a
# mutant survives that no reviewer listed as equivalent.
#
# Usage: scripts/mutation.sh [MODULE ...]    (dotted module names; default: every
#                                              critical module)
# Environment: MUTMUT_MAX_CHILDREN  mutmut worker processes (default 5; the
#                                   machine is shared, so keep it low)
set -euo pipefail

cd "$(dirname "$0")/.."

module_path() {
  echo "src/$(printf '%s' "$1" | tr . /).py"
}

requested=()
if [ "$#" -gt 0 ]; then
  for module in "$@"; do
    requested+=("$module")
  done
else
  # A failing command substitution aborts here, so an error never reads as an
  # empty module list.
  listing="$(uv run --frozen python scripts/mutation_gate.py --list)"
  while IFS= read -r module; do
    if [ -n "$module" ]; then
      requested+=("$module")
    fi
  done <<< "$listing"
fi

# mutmut aborts when its name filters match nothing, so a module whose file does
# not exist yet is dropped.
selected=()
for module in ${requested[@]+"${requested[@]}"}; do
  if [ -f "$(module_path "$module")" ]; then
    selected+=("$module")
  fi
done

if [ "${#selected[@]}" -eq 0 ]; then
  echo "mutation gate: OK (no critical module present)"
  exit 0
fi

# A pragma hides mutants from the gate, so a critical module may not hold one.
pragma_found=0
for module in "${selected[@]}"; do
  if grep -Hn "pragma: no mutate" "$(module_path "$module")"; then
    pragma_found=1
  fi
done
if [ "$pragma_found" -ne 0 ]; then
  echo "pragma: no mutate is not allowed in critical modules"
  exit 1
fi

filters=()
for module in "${selected[@]}"; do
  filters+=("$module.*")
done

uv run --frozen mutmut run --max-children "${MUTMUT_MAX_CHILDREN:-5}" "${filters[@]}"
uv run --frozen python scripts/mutation_gate.py "${selected[@]}"
