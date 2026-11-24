# asago-stpa agent guide

asago-stpa is a Python library and command line that runs the STPA-Sec method over a
use case, risk cards and an optional tool catalog. It writes `analysis.json` and
`report.md`. Code asks the questions; a model answers them.

## Commands

Run every command through `uv run --frozen` so the locked environment is used.

```bash
uv sync --frozen
uv run --frozen pytest -q -p no:cacheprovider
uv run --frozen ruff check src tests scripts
uv run --frozen ruff format --check src tests scripts
scripts/quality.sh
scripts/mutation.sh [MODULE ...]
uv run --frozen python scripts/mutation_gate.py --list
uv run --frozen python scripts/gen_contract.py --check
uv run --frozen python -m asago_stpa.testing.record tests/cases/CASE
```

`scripts/quality.sh` runs ruff and then `scripts/crap.sh`. The gate scripts share
`.coverage`, `lcov.info` and `mutants/`, so run one at a time in a checkout. Use
`uv run --frozen crap4py` and `uv run --frozen mutmut`, never a copy found on
`PATH`.

`scripts/mutation.sh` mutation-tests the critical modules that exist (the list is
`CRITICAL_MODULES` in `scripts/mutation_gate.py`) and fails on any mutant that no
test detects. Pass module names to check one module, for example
`scripts/mutation.sh asago_stpa.logic.cubes`. It uses 7 worker processes; set
`MUTMUT_MAX_CHILDREN` to change that. Fix a survivor with a test. List it in
`mutation/equivalent-mutants.toml` only when no test can tell it from the original,
with its name, the sha256 of its `mutmut show` output and the reason. Never
suppress a mutant with `# pragma: no mutate`; the script rejects it.

## Layout

- `src/asago_stpa/`: the package. Tests in `tests/` mirror it.
- `scripts/`: quality gates and development tools. Shell scripts run under macOS
  `/bin/bash` 3.2: no `mapfile`, no associative arrays, and expand a possibly
  empty array as `${arr[@]+"${arr[@]}"}`.
- `tests/cases/`: recorded replay cases, each with inputs, expectations and a
  replay file.

## Rules

- Write Python 3.12 in a data-oriented style: pure functions over frozen values,
  no global mutable state, no decorator registries.
- Make records and claims frozen Pydantic models with `extra="forbid"`. Use tuples
  or sorted sets for collections, never mapping fields. The same data always
  serialises to the same bytes.
- Keep every function and method at CRAP 10 or lower. Aim for cyclomatic
  complexity of 7 or lower, and split a function instead of exempting it. Never
  add `# pragma: no cover` under `src`.
- Bound every loop that could run until nothing changes with `for _ in range(bound)`.
  Raise an error when a correct run reaches the bound, and test that case.
- Keep tests offline and deterministic. No test calls a model endpoint or the
  network. `tests/conftest.py` derandomises Hypothesis so a property test kills a
  mutant the same way on every run.
- Use made-up names in tests and examples: families `fam-alpha`, models
  `model-a`, hosts under `.invalid`. Assemble any API key at run time.
- Never write an API key to a log, journal, replay file, `analysis.json` or error
  message.
- Regenerate a replay file only with the recording command, never by hand.
- Cite the published literature (the STPA Handbook, Thomas's course material)
  in method text, or cite nothing.
- Follow Conventional Commits, such as `feat(solver): add sparse input`. Add no AI
  co-author trailer and no generated-by footer.
- Stage files by name. Never run `git add -A`, `git add .` or `git add -u`.
