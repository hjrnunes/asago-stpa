# asago-stpa

asago-stpa runs the STPA-Sec method over a use case, a set of risk cards and an
optional catalog of agent tools. It writes `analysis.json`, a machine-checked
record validated against a published JSON Schema, and `report.md`, a readable
report in the style of the STPA Handbook tables.

The package is at an early stage. The repository currently holds the project
scaffold; the method engine, the analysis contract and the command line arrive
in later changes.

## How the method runs

Code asks the questions and a model answers them. Code lists the items to
examine, renders each question from a cited template, checks every answer and
records what is known, unknown or in conflict. The model never decides what to
ask, and it never resolves a conflict between claims; a person does.

The method follows the STPA-Sec steps from the STPA Handbook (Leveson and
Thomas, 2018):

1. Define the purpose of the analysis: scope, losses, vulnerabilities and
   constraints.
2. Model the control structure.
3. Identify unsafe control actions.
4. Identify causal loss scenarios, then derive solution-neutral requirements.

Every question is recorded in a ledger, so a run reports what it covered and
what it left open. The ledger counts questions; the request records count
model calls. The two numbers are always reported separately.

## What it does not do

- It does not map findings to security taxonomies.
- It does not design or run tests, and it runs no attacks.
- It does not verify a system formally. "Formal" here means a prescribed,
  citable procedure with accounting.
- It does not claim that a model's answers are correct. Coverage is
  accounting; correctness is evaluated separately.
- Scheming or deliberately subversive model behaviour is out of scope.

## Requirements

- Python 3.12 (pinned in `.python-version`)
- [uv](https://docs.astral.sh/uv/)

## Development

Install the locked environment and run the tests:

```bash
uv sync --frozen
uv run --frozen pytest -q
```

Run the full quality gate before every commit. It runs `ruff check`,
`ruff format --check` and the CRAP gate:

```bash
scripts/quality.sh
```

The CRAP gate runs the test suite with branch coverage and fails when any
function in `src/asago_stpa` scores above 10 on the CRAP metric (change risk
anti-patterns: complexity weighted by missing coverage). It also fails when a
`# pragma: no cover` comment appears under `src`. To check chosen files only,
pass their paths:

```bash
scripts/crap.sh src/asago_stpa/example.py
```

The gate writes coverage data to `.coverage` and LCOV data to `lcov.info`.
Set `COVERAGE_FILE` and `LCOV_FILE` to write them elsewhere. Run one gate at a
time in a checkout, because every run overwrites those files.

Tests run offline. No test calls a model endpoint.

## Layout

| Path | Content |
| --- | --- |
| `src/asago_stpa/` | The package |
| `tests/` | Tests, which mirror the layout of `src/` |
| `scripts/` | Quality gates and development tools |
| `.github/workflows/` | Continuous integration |
