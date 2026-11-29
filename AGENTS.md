# asago-stpa agent guide

asago-stpa is a Python library and command line that runs the STPA-Sec method over a
use case, risk cards and an optional tool catalog. It writes `analysis.json` and
`report.md`. Code asks the questions; a model answers them.

## Commands

Run every command through `uv run --frozen` so the locked environment is used.

```bash
uv sync --frozen
uv run --frozen pytest -q -p no:cacheprovider -n 4 --dist loadgroup
uv run --frozen ruff check src tests scripts
uv run --frozen ruff format --check src tests scripts
scripts/quality.sh
scripts/mutation.sh [MODULE ...]
uv run --frozen python scripts/mutation_gate.py --list
uv run --frozen python scripts/gen_contract.py --check
uv run --frozen python -m asago_stpa.testing.record tests/cases/CASE
scripts/crap.sh [FILE ...]
uv run --frozen asago-stpa analyse|resolve|validate|schema|method ...
```

Run the suite with `-n 4` and never `-n auto`, which takes every core. A replay
of a recorded case costs from 25 to 125 seconds, so the tests that read one share
it through `tests/case_replays.py`, and `@pytest.mark.xdist_group(name=...)`
with `--dist loadgroup` keeps the tests of one case on one worker. A test that
reads a replayed case needs the mark of that case and `@pytest.mark.replay_heavy`. `tests/conftest.py` closes the
network for the whole session.
`scripts/quality.sh` runs ruff and then `scripts/crap.sh`. The gate scripts share
`.coverage`, `lcov.info` and `mutants/`, so run one at a time in a checkout. Use
`uv run --frozen crap4py` and `uv run --frozen mutmut`, never a copy found on
`PATH`.

`scripts/mutation.sh` mutation-tests the critical modules that exist (the list is
`CRITICAL_MODULES` in `scripts/mutation_gate.py`) and fails on any mutant that no
test detects. Pass module names to check one module, for example
`scripts/mutation.sh asago_stpa.logic.cubes`. It uses 5 worker processes by
default; set `MUTMUT_MAX_CHILDREN` to change that. The mutation run selects
tests with `-m "not replay_heavy"` (`pytest_add_cli_args_test_selection` in
`pyproject.toml`): one pass over the tests that replay a recorded case takes
hours inside mutmut, so those tests carry `@pytest.mark.replay_heavy` and only a
mutation run leaves them out. A plain `pytest` run, `scripts/quality.sh` and
`scripts/crap.sh` still run them. `tests/test_mutation_selection.py` lists the
marked tests and fails when a test that reads a replayed case lacks the marker.
A mutant that only a replay test would catch needs a unit test, or a reviewed
entry as equivalent. Fix a survivor with a test. List it in
`mutation/equivalent-mutants.toml` only when no test can tell it from the original,
with its name, the sha256 of its `mutmut show` output and the reason. Never
suppress a mutant with `# pragma: no mutate`; the script rejects it.

## Command line

`asago-stpa` has five commands: `analyse`, `resolve`, `validate`, `schema` and
`method`. `README.md` documents their options and exit codes. Three facts matter
when you change them:

- A replay run (`--replay FILE`) needs no approval file. A live run
  (`--profile <name> --profiles <file> [--approved-profiles <file>]`) fails closed
  with exit 2 before it reads a secret when no approved-profiles file lists the
  profile's family.
- The tool looks for the approved-profiles file in this order: the option, the
  `ASAGO_STPA_APPROVED_PROFILES` variable,
  `$XDG_CONFIG_HOME/asago-stpa/approved-profiles.toml`, then
  `$HOME/.config/asago-stpa/approved-profiles.toml`. The file holds
  `families = ["fam-alpha"]`. Tests point both configuration variables at a
  temporary directory.
- Exit 0 means the command wrote a valid bundle, even when the run status is
  `incomplete`. Exit 1 means a replay miss, a loop bound or an invalid bundle, and
  exit 2 means a usage or input error. Exit 1 and 2 write no bundle. A live run (with
  `--profile`) appends one line per model request to `<out>/diagnostics.jsonl` as
  each request ends, so it may leave that file after exit 1 or 2. The file is no
  part of the contract; `README.md` lists its fields. A bundle that breaks the
  contract leaves `<out>/failed-snapshot.json` (issues and bundle) after exit 1; it
  is a diagnostic too.

## Release check

Run these one at a time before a release:

1. `scripts/quality.sh`: ruff, then the CRAP gate.
2. `uv run --frozen python scripts/gen_contract.py --check`: the published schema
   and fixtures match their builders.
3. The mutation gate over the 20 critical modules, in batches. Run
   `MUTMUT_MAX_CHILDREN=5 scripts/mutation.sh <modules>` once per batch, then run
   `uv run --frozen python scripts/mutation_gate.py` with no argument: it judges
   all 20 modules from the saved results. Each batch runs for a long time, so
   redirect its output to a file and run nothing else from the gate scripts
   meanwhile. The result is current while no commit after the batches touches
   `src`, `mutation`, `pyproject.toml` or `uv.lock`; after such a commit, rerun
   `scripts/mutation.sh <module>` for each module the commit touches.

The conformance tests in `tests/conformance/` check the method registry (every
action cites a source or is labelled ours, has a procedure and matches the
ownership tables), every finding rule named in `src`, the offline replay of the
recorded cases and the README note on the published fixtures.

## Layout

- `src/asago_stpa/`: the package. Tests in `tests/` mirror it.
- `scripts/`: quality gates and development tools. Shell scripts run under macOS
  `/bin/bash` 3.2: no `mapfile`, no associative arrays, and expand a possibly
  empty array as `${arr[@]+"${arr[@]}"}`.
- `tests/cases/`: recorded replay cases, each with inputs, expectations and a
  replay file. Rerecord a case with the recording command above after you change
  the method, its script or its inputs.
- `tests/conformance/`: lints over the registry and the source tree, and the
  offline replay of the cases.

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
