#!/bin/bash
# Quality gate: ruff check, ruff format check, then the CRAP gate.
set -euo pipefail

cd "$(dirname "$0")/.."

uv run --frozen ruff check src tests scripts
uv run --frozen ruff format --check src tests scripts
scripts/crap.sh
