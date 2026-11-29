# asago-stpa

asago-stpa runs the STPA-Sec method over a use case, a set of risk cards and an
optional catalog of agent tools. It writes `analysis.json`, a machine-checked
record validated against a published JSON Schema, and `report.md`, a readable
report in the style of the STPA Handbook tables.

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

## Install

Install the locked environment. The command also installs the `asago-stpa`
console script into it:

```bash
uv sync --frozen
```

Run every command below through `uv run --frozen`, which uses that
environment.

## Command line

The command line has five commands:

| Command | What it does |
| --- | --- |
| `asago-stpa analyse` | Runs the method and writes `analysis.json` and `report.md`. |
| `asago-stpa resolve` | Applies a person's decisions on claim conflicts and continues the run. |
| `asago-stpa validate` | Checks an `analysis.json` against the contract and prints the issues as a JSON list. |
| `asago-stpa schema` | Prints the published JSON Schema. |
| `asago-stpa method` | Lists the actions of the method with their kind, label and sources. |

Run `uv run --frozen asago-stpa COMMAND --help` for every option.

### Replay a recorded run

A replay run answers every model request from a recorded file, so it needs no
model, no network and no approval file. The repository holds three recorded
cases under `tests/cases/`: `payments-tools`, `payments-sparse` and
`klarna-degraded`. This command replays the first:

```bash
case=tests/cases/payments-tools
out="$(mktemp -d)"
uv run --frozen asago-stpa analyse \
  --use-case "$case/inputs/use-case.md" \
  --risks "$case/inputs/risks.json" \
  --tools "$case/inputs/tools.json" --tools-completeness complete \
  --supporting "$case/inputs/supporting/procedures-note.md" \
  --replay "$case/replay.jsonl" \
  --out "$out"
```

A replay answers only the requests that its recording holds, so pass the same
inputs that the case was recorded with. `payments-sparse` and
`klarna-degraded` take neither `--tools` nor `--supporting`.

The command prints the run status, the handoff status, the number of model
requests and the number of questions, then writes `analysis.json` and
`report.md` into the `--out` directory. Check the result:

```bash
uv run --frozen asago-stpa validate "$out/analysis.json"
```

`validate` prints `[]` when the file has no issue.

A handoff status of `complete` means the run built the handoff. It does not
mean the analysis found loss scenarios or requirements. When the handoff offers
none, the run status (for example `closed_with_unknowns`), the number of
unknown questions and the `coverage` rows in `analysis.json` say why. The
Status section of `report.md` then adds lines that name the furthest funnel
stage any branch reached, how many questions ended `unknown` or
`not_assessable`, and the first action none of whose questions got an answer.

A question ends `unknown` with a reason that starts with
`invalid_after_corrections:`, or is `identical_failure`, when no reply to it was
valid. If another action requires the action of that question, the actions that
need it wait. When the run has nothing else to do, it asks each such question
once more, with no correction and no earlier reply in the request, if the request
budget has a request left. That ask has corrections of its own, up to
`max_corrections`. The attempts of the question stand one past `max_corrections`
from the ask on, and `report.md` lists it under "Asked again after invalid
replies" with its final status. A question that fails the ask and its corrections
stays held: the run asks none of the questions of the actions that need it, runs
none of their deterministic checks and ends `incomplete`. `report.md` lists the
question under "Questions holding later steps", and the note on standard error
ends with `; held by` and its key. A model that answers `unknown` itself, and a
question of an action that nothing requires, end the run `closed_with_unknowns`
as before.

The `resolve` command applies the decisions in a YAML file to an analysis
and continues the run. Each decision names the sha256 of the `analysis.json`
that the person read, and `--person` names the reviewer:

```bash
uv run --frozen asago-stpa resolve \
  --analysis "$case/analysis.json" \
  --resolutions "$case/resolutions.yaml" \
  --person <reviewer> \
  --replay "$case/replay.jsonl" \
  --out "$(mktemp -d)"
```

### Exit codes

| Code | Meaning |
| --- | --- |
| 0 | The command succeeded. `analyse` and `resolve` write a valid bundle for every run status, including `incomplete`; then standard error carries a `note:` line. |
| 1 | A runtime failure: a replay request the recording does not hold, a loop that reached its bound, or an invalid bundle. The command writes no bundle. `validate` also returns 1 when the file has issues. A live run may leave `diagnostics.jsonl` (see [Diagnostics log](#diagnostics-log)). |
| 2 | A usage or input error, such as a bad option, an unreadable file or an unapproved profile. The command writes no bundle. A live run that fails after its first request may leave `diagnostics.jsonl`. |

Three options bound a run: `--max-requests N` caps the model requests of the
whole run (default 400), `--max-tokens N` caps the input and output tokens that
the requests report (default 3000000), and `--batch-cap N` (20 to 30, default
25) caps the questions in one request. A run that reaches a cap stops
`incomplete`. `resolve` takes `--max-requests` and `--max-tokens` too.

### Live run

A live run sends the requests that no replay answers to a model endpoint. Name
a profile and the file that holds it:

```bash
uv run --frozen asago-stpa analyse \
  --use-case <use-case.md> --risks <risks.json> \
  [--tools <tools.json> --tools-completeness complete|partial] \
  [--supporting <document>] \
  --profile <name> --profiles <file> [--approved-profiles <file>] \
  [--record <replay.jsonl>] [--max-requests <n>] [--max-tokens <n>] \
  --out <directory>
```

`--record` appends each live reply to a replay file, so a later replay run
reproduces the run. `resolve` takes the same `--profile`, `--profiles`,
`--approved-profiles`, `--record`, `--max-requests` and `--max-tokens` options.

The profiles file is a YAML mapping from a profile name to its settings. A
profile needs `base_url`, `model` and `api_key`:

```yaml
fam-alpha-small:
  base_url: https://gateway.invalid/v1
  model: model-a
  api_key: <secret>
```

A profile may also set `stop`, a list of one to four non-empty strings that the
tool sends as the request's `stop` sequences. A sequence of blank lines
(`"\n\n\n"`) ends a whitespace runaway early. An empty list leaves `stop` unset.
No shipped profile sets it, and the gateway's handling of it is unverified. The
field does not enter a replay key.

The tool never writes the key to a log, a replay file, `analysis.json`, the
diagnostics log or an error message.

#### Diagnostics log

A run with `--profile` also writes `diagnostics.jsonl` into the `--out`
directory, next to `analysis.json` and `report.md`. The file holds one JSON
object per line and one line per model request, in request order. The tool
appends each line as its request ends, so a run that fails or that you kill
leaves the lines of the requests before it. The file is a debugging aid: it is
not part of the contract, no schema describes it, and it changes no replay key,
no replay line and no byte of `analysis.json`.

A run without `--profile` (a replay-only run) writes no log and leaves `--out`
as it finds it. With `--profile` and `--replay`, every request gets a line,
those the replay answers included; `acquirer` tells them apart.
`analyse` replaces an existing `diagnostics.jsonl` when it starts. `resolve`
continues an earlier run, so it appends to the file. The file is created with
the first line, so a run that fails before its first request leaves none.

#### Failed snapshot

When the bundle of a finished run breaks the contract, the command exits 1 and
writes no `analysis.json` or `report.md`. It writes `failed-snapshot.json` into
`--out` instead: `diagnostic_only`, the `issues` and the `bundle` that failed
them. The file is a debugging aid, not part of the contract, and no command
reads it.

Each line holds these fields, sorted by name:

| Field | Type | Meaning |
| --- | --- | --- |
| `request_id` | string | The id of the request, as in `snapshot.requests`. |
| `family` | string | The request family. |
| `attempt` | integer | The largest attempt count among the questions of the request. |
| `pass_index` | integer | The pass the request was prepared in. |
| `children` | list of strings | The question keys, as `action\|subject\|scope`. The count is the length of the list. |
| `system_chars`, `user_chars` | integer | The characters of the system and user message. Their sum is the width of the prompt. |
| `input_tokens`, `output_tokens` | integer | The tokens the transport reports; 0 when it reports none. |
| `reasoning_tokens` | integer or null | `usage.completion_tokens_details.reasoning_tokens` when the transport reports it, else null. |
| `finish_reason` | string or null | The `finish_reason` of the first choice, such as `stop` or `length`, else null. |
| `max_completion_tokens` | integer or null | The output token cap the request sent, else null when the profile sets none. |
| `transport_retries` | integer | The retries the transport made. |
| `reply_chars` | integer | The characters of the reply text. |
| `acquirer`, `model_profile` | string or null | Who answered: `llm` or the replay's recorded acquirer, and the profile name. Both are null when the request failed. |
| `outcome` | string | `applied`, `partial`, `decode_failed`, `identical_failure` (the request outcomes of the ledger), or `transport_error` when the acquirer failed (a transport failure or a replay miss). |
| `decoded` | boolean or null | Whether the reply decoded into children. Null when no reply came back. |
| `corrections` | list of strings | One entry for each child the reply left rejected, as `c<n>: <reason>`, at most 300 characters each. The reason is the message the engine gave: a decode failure, an invalid child, a blocking finding, or `identical_failure` and `invalid_after_corrections: ...` for a question that ended unknown. |
| `error` | string or null | The class name of the failure when `outcome` is `transport_error`, and nothing else about it. |
| `seconds` | number | The wall-clock seconds of the model call, to the millisecond. |

A line never holds the prompt, the reply text, a key, a header or the endpoint.
A correction reason can quote a short part of the reply, such as a field name or
a value the engine refused, so treat the file as you treat the run's other
outputs. If the engine raises an error while it settles a reply, the request
leaves no line.

Sample line (wrapped here; the file holds it on one line):

```json
{"acquirer":"llm","attempt":0,"children":["define_scope|doc-use-case|"],
"corrections":["c1: the reply holds no child 'c1'"],"decoded":true,"error":null,
"family":"define_purpose","finish_reason":"stop","input_tokens":2105,
"max_completion_tokens":8192,"model_profile":"fam-alpha",
"outcome":"partial","output_tokens":412,
"pass_index":1,"reasoning_tokens":380,"reply_chars":16,
"request_id":"945769b408c16e40","seconds":14.208,"system_chars":2794,
"transport_retries":0,"user_chars":8316}
```

#### Approved profiles

A live run fails closed. Before it reads any secret, it checks that an
approved-profiles file lists the profile's family, and it exits with code 2
when no file does. A profile belongs to a family when its name equals the
family or starts with the family and a dash. The tool looks for the file in
this order and uses the first one that applies:

1. The `--approved-profiles` option.
2. The `ASAGO_STPA_APPROVED_PROFILES` environment variable.
3. `$XDG_CONFIG_HOME/asago-stpa/approved-profiles.toml`.
4. `$HOME/.config/asago-stpa/approved-profiles.toml`.

The file is TOML with one key, a list of families:

```toml
families = ["fam-alpha"]
```

With this file, the profile `fam-alpha-small` above is approved. Keep the file
out of the repository.

## Development

Run the tests:

```bash
uv run --frozen pytest -q -p no:cacheprovider -n 4 --dist loadgroup
```

Use `-n 4` and not `-n auto`, which takes every core. Tests run offline. No
test calls a model endpoint or the network, and the test session refuses every
socket connection.

### Quality gate

Run the quality gate before every commit. It runs `ruff check`,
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

### Mutation gate

The mutation gate mutates the critical modules and fails when a mutant
survives that no test detects. Run all critical modules, or name one:

```bash
scripts/mutation.sh
scripts/mutation.sh asago_stpa.logic.current
```

The full run is slow. The list of critical modules is
`CRITICAL_MODULES` in `scripts/mutation_gate.py`; print it with:

```bash
uv run --frozen python scripts/mutation_gate.py --list
```

The mutation run selects tests with `-m "not replay_heavy"`
(`pytest_add_cli_args_test_selection` in `pyproject.toml`). A test that replays a
recorded case costs from 25 to 125 seconds outside mutmut and hours in one pass
inside it, so those tests carry `@pytest.mark.replay_heavy`. A plain `pytest` run,
`scripts/quality.sh` and `scripts/crap.sh` still run them.
`tests/test_mutation_selection.py` lists the marked tests and fails when a test
that reads a replayed case lacks the marker. A mutant that only a replay test
would catch needs a unit test, or a reviewed entry as equivalent.

Run the 20 critical modules in batches: `scripts/mutation.sh <modules>` for each
batch, then `scripts/mutation_gate.py` with no argument to judge all 20 modules
from the saved results. Set `MUTMUT_MAX_CHILDREN=5` on a shared machine. The
result stays current until a commit touches `src`, `mutation`, `pyproject.toml`
or `uv.lock`; rerun the modules that commit touches.

```bash
MUTMUT_MAX_CHILDREN=5 scripts/mutation.sh asago_stpa.logic.cubes asago_stpa.core
uv run --frozen python scripts/mutation_gate.py
```

List a surviving mutant in `mutation/equivalent-mutants.toml` only when no test
can tell it from the original, and give the reason.

The gates write coverage data to `.coverage`, LCOV data to `lcov.info` and
mutants to `mutants/`. Run one gate at a time in a checkout, because every run
overwrites those files.

### Recorded cases

Each directory under `tests/cases/` holds a case: inputs, a scripted set of
answers, expectations and the recorded outputs. Record a case again after you
change the method, its script or its inputs, and commit what the command
writes:

```bash
uv run --frozen python -m asago_stpa.testing.record tests/cases/<case>
```

The command writes `replay.jsonl`, `analysis.json` and, when the case has
decisions, `analysis-resolved.json`. Never edit a replay file by hand.

### Contract

The published JSON Schema lives in `schema/`, with a copy inside the package.
The fixtures in `tests/fixtures/analysis/` are built from hand-written
builders. Check that the schema copies and the fixtures match what the builders
produce, and regenerate them after a deliberate change:

```bash
uv run --frozen python scripts/gen_contract.py --check
uv run --frozen python scripts/gen_contract.py --write
```

The fixtures in `tests/fixtures/analysis/` are partial examples of the
`analysis.json` contract: they hold risk cards but no risk dispositions and no
responsibility allocations, so the method's own checks would report findings
that the fixtures do not record. The recorded cases are complete runs.

## Layout

| Path | Content |
| --- | --- |
| `src/asago_stpa/` | The package |
| `tests/` | Tests, which mirror the layout of `src/` |
| `tests/cases/` | Recorded cases: inputs, script, replay file and outputs |
| `tests/fixtures/analysis/` | Published example bundles |
| `schema/` | The published JSON Schema |
| `scripts/` | Quality gates and development tools |
| `mutation/` | Reviewed equivalent mutants |
| `.github/workflows/` | Continuous integration |
