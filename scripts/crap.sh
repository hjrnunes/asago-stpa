#!/bin/bash
# CRAP gate: runs the test suite with branch coverage, then fails when any function
# in the given files scores above 10 on the CRAP metric.
#
# Usage: scripts/crap.sh [PATH ...]    (paths are relative to the repository root;
#                                        default: src/asago_stpa)
# Environment: COVERAGE_FILE  coverage data file (default .coverage)
#              LCOV_FILE      LCOV report file (default lcov.info)
set -euo pipefail

cd "$(dirname "$0")/.."

lcov="${LCOV_FILE:-lcov.info}"
coverage_data="${COVERAGE_FILE:-.coverage}"
report="crap-report.txt"

if [ "$#" -eq 0 ]; then
  set -- src/asago_stpa
fi

# A pragma hides branches from the score, so the gate refuses it.
if grep -rn "pragma: no cover" src; then
  echo "pragma: no cover is not allowed in src/"
  exit 1
fi

rm -f "$lcov" "$coverage_data"

# The whole suite runs so that coverage is the suite's, not one file's. Four
# workers share the machine with other work, and `--dist loadgroup` keeps the
# tests of one recorded case on one worker. pytest-cov merges the workers' data
# into `$coverage_data` before it writes the report.
if ! COVERAGE_FILE="$coverage_data" uv run --frozen pytest -q -p no:cacheprovider \
  -n 4 --dist loadgroup --cov --cov-branch --cov-report="lcov:$lcov"; then
  echo "CRAP gate: tests failed"
  exit 1
fi

if ! uv run --frozen crap4py "$@" --lcov "$lcov" --max-crap 10 | tee "$report"; then
  echo "CRAP gate: failed"
  exit 1
fi

# crap4py skips rows without coverage when it applies --max-crap.
if grep -q "N/A" "$report"; then
  echo "CRAP gate: coverage N/A"
  exit 1
fi

echo "CRAP gate: OK"
