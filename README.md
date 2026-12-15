# asago-stpa

asago-stpa runs the STPA-Sec method over a use case, a set of risk cards and an
optional catalog of agent tools. It writes `analysis.json`, a machine-checked
record validated against a published JSON Schema. A reader renders the analysis
from that file.

## How the method runs

Code asks the questions and a model answers them. Code lists the items to
examine, renders each question from a cited template, checks every answer and
records what is known, unknown or in conflict. The model never decides what to
ask, and it never resolves a conflict between claims; a person does.

The run is a forward-only pipeline of five stages that follow the STPA-Sec steps
of the STPA Handbook (Leveson and Thomas, 2018). Each stage reads the frozen
tables of the stages before it and never changes them:

1. Purpose: scope, losses, stakeholders, vulnerabilities and constraints.
2. Structure: entities, responsibilities, control actions, information flows and
   the tools that no action uses.
3. Process models: one request for each controller, then the claims about what
   it believes and how fresh that belief is. Code compares the claims.
4. Unsafe control actions: the context each action reads, then the judgement of
   every action type in every context.
5. Scenarios and requirements: loss scenarios from the seeds of each unsafe
   control action, then solution-neutral requirements, then one verdict for
   each pair of a causal factor and an input risk the graph offers it
   (`tests`, `motivated_only` or `unresolved`).

A stage ends in a freeze marker. After Stage 3, an open conflict between claims
stops the run (the checkpoint): `analyse` writes an `incomplete` bundle with a
`blocked` handoff and exits 0. A person decides the conflict, and `resolve`
continues at Stage 4. The design is in `src/asago_stpa/pipeline/README.md`.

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
| `asago-stpa analyse` | Runs the method and writes `analysis.json`. |
| `asago-stpa resolve` | Applies a person's decisions on claim conflicts and continues the run. |
| `asago-stpa validate` | Checks an `analysis.json` against the contract and prints the issues as a JSON list. |
| `asago-stpa schema` | Prints the published JSON Schema. |
| `asago-stpa method` | Lists the Handbook obligations with their stage, label and sources. `--stage 1..5` shows one stage; `--format md\|json`. |

Run `uv run --frozen asago-stpa COMMAND --help` for every option.

### Replay a recorded run

A replay run answers every model request from a recorded file, so it needs no
model, no network and no approval file. Make a recording with a live run and
`--record`; a replay answers only the requests that its recording holds, so
pass the same inputs and the same version of the code. Three cases hold a
recording and their inputs: `payments-tools`, `payments-sparse` and
`klarna-degraded`. Each case folder has `inputs/` and `v2/recording.jsonl`.

```bash
case=tests/cases/payments-tools
out="$(mktemp -d)"
uv run --frozen asago-stpa analyse \
  --use-case "$case/inputs/use-case.md" \
  --risks "$case/inputs/risks.json" \
  --tools "$case/inputs/tools.json" --tools-completeness complete \
  --supporting "$case/inputs/supporting/procedures-note.md" \
  --replay "$case/v2/recording.jsonl" \
  --out "$out"
```

`payments-sparse` and `klarna-degraded` take neither `--tools` nor
`--supporting`.

The command prints the run status, the handoff status, the number of model
requests and the number of questions, then writes `analysis.json` into the
`--out` directory. Check the result:

```bash
uv run --frozen asago-stpa validate "$out/analysis.json"
```

`validate` prints `[]` when the file has no issue.

A handoff status of `complete` means the run built the handoff. It does not
mean the analysis found loss scenarios or requirements. When the handoff offers
none, the run status (for example `closed_with_unknowns`), the number of
unknown questions and the `coverage` and `risk_summary` entries in
`analysis.json` say why.

A question ends `unknown` with a reason that starts with
`invalid_after_corrections:` when no reply to it was valid after the
corrections (up to `max_corrections`). The stage goes on without it, and the
bundle records the question. A run
whose last stage did not freeze, whose budget ran out or that holds an open
conflict ends `incomplete`, and the note on standard error says which stages
finished (`stages done: 1-3`).

The `resolve` command applies the decisions in a YAML file to an analysis
and continues the run from the first stage that has not frozen. Each decision
names the sha256 of the `analysis.json` that the person read, and `--person`
names the reviewer:

```bash
uv run --frozen asago-stpa resolve \
  --analysis <analysis.json> \
  --resolutions <resolutions.yaml> \
  --person <reviewer> \
  --profile <name> --profiles <file> \
  --out "$(mktemp -d)"
```

### Exit codes

| Code | Meaning |
| --- | --- |
| 0 | The command succeeded. `analyse` and `resolve` write a valid bundle for every run status, including `incomplete`; then standard error carries a `note:` line. |
| 1 | A runtime failure: a replay request the recording does not hold, a transport failure, or an invalid bundle. A replay miss writes no bundle; a transport failure writes the state before the failing request as an `incomplete` bundle and a `note:` line on standard error that names the stop reason. `validate` also returns 1 when the file has issues. A live run may leave `diagnostics.jsonl` (see [Diagnostics log](#diagnostics-log)). |
| 2 | A usage or input error, such as a bad option, an unreadable file or an unapproved profile. The command writes no bundle. A live run that fails after its first request may leave `diagnostics.jsonl`. |

Three options shape a run: `--max-requests N` caps the model requests of the
whole run (default 800), `--max-tokens N` caps the input and output tokens that
the requests report (default 5000000; when the option is absent the tool reads
`ASAGO_STPA_MAX_TOKENS`, which must be a positive integer), and `--concurrency N` (1 to 8, default 4)
sets the requests in flight at once. `--stage4-votes N` (1 to 5, default 3) sets how many times Stage 4 judges each control action with the same prompt; a cell is kept when a majority of the votes that answered agree on its verdict, and the finding `uca.vote_consensus` reports the hazardous cells the majority outvoted. With 1 vote the call keeps the empty scope; with more, the calls are scoped `v1`, `v2`, ... and the replay file must hold each. `--batch-cap` is deprecated and does
nothing; the CLI prints a note when you give it. A run logs a warning on
standard error when it has used 80% of the token cap. A run that reaches a cap
stops `incomplete`; the summary prints `budget_exhausted: yes (token_cap: ...)`
(or `request_cap`), and a live run appends `{"event":"budget_exhausted",...}` to
`diagnostics.jsonl`, so a cap halt differs from a structural failure. `resolve` takes `--max-requests` and `--max-tokens` too.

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
directory, next to `analysis.json`. The file holds one JSON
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
writes no `analysis.json`. It writes `failed-snapshot.json` into
`--out` instead: `diagnostic_only`, the `issues` and the `bundle` that failed
them. The file is a debugging aid, not part of the contract, and no command
reads it.

Each line holds these fields, sorted by name:

| Field | Type | Meaning |
| --- | --- | --- |
| `request_id` | string | The id of the request, as in `snapshot.requests`. |
| `family` | string | The call family, such as `stage1_purpose` or `stage4_judge_action`. |
| `attempt` | integer | The attempt of the request: 0 for the first, then one more for each correction. |
| `pass_index` | integer | Always 0; the pipeline has no passes. |
| `children` | list of strings | The question key, as `action\|subject\|scope`. |
| `system_chars`, `user_chars` | integer | The characters of the system and user message. Their sum is the width of the prompt. |
| `input_tokens`, `output_tokens` | integer | The tokens the transport reports; 0 when it reports none. |
| `reasoning_tokens` | integer or null | `usage.completion_tokens_details.reasoning_tokens` when the transport reports it, else null. |
| `finish_reason` | string or null | The `finish_reason` of the first choice, such as `stop` or `length`, else null. |
| `max_completion_tokens` | integer or null | The output token cap the request sent, else null when the profile sets none. |
| `transport_retries` | integer | The retries the transport made. |
| `reply_chars` | integer | The characters of the reply text. |
| `acquirer`, `model_profile` | string or null | Who answered: `llm` or the replay's recorded acquirer, and the profile name. Both are null when the request failed. |
| `outcome` | string | `applied` when the reply passed the stage's checks, `decode_failed` when it did not (a correction follows), or `transport_error` when the acquirer failed (a transport failure or a replay miss). |
| `decoded` | boolean or null | Whether the reply passed the checks. Null when no reply came back. |
| `corrections` | list of strings | For a rejected reply, its first problem as `c1: <reason>`, at most 300 characters. |
| `error` | string or null | The class name of the failure when `outcome` is `transport_error`, and nothing else about it. |
| `calls` | list of objects | Present only for a two-step request: one entry for each call (`reason`, then `extract`) with its `call`, `request_id` (suffixed `#reason` or `#extract`), tokens and retries. |
| `seconds` | number | The wall-clock seconds of the model call, to the millisecond. |

A line never holds the prompt, the reply text, a key, a header or the endpoint.
A correction reason can quote a short part of the reply, such as a field name or
a value the engine refused, so treat the file as you treat the run's other
outputs. If the engine raises an error while it settles a reply, the request
leaves no line.

Sample line (wrapped here; the file holds it on one line):

```json
{"acquirer":"llm","attempt":0,"children":["stage1_purpose|doc-use-case|"],
"corrections":["c1: risk R2 has no disposition"],"decoded":false,"error":null,
"family":"stage1_purpose","finish_reason":"stop","input_tokens":2105,
"max_completion_tokens":8192,"model_profile":"fam-alpha",
"outcome":"decode_failed","output_tokens":412,
"pass_index":0,"reasoning_tokens":380,"reply_chars":16,
"request_id":"945769b408c16e40","seconds":14.208,"system_chars":2794,
"transport_retries":0,"user_chars":8316}
```

#### Provider-call log

A run with `--profile` also writes `provider-calls.jsonl` into `--out`: one
line per model request, appended as the request ends, with the verbatim system
and user messages and the reply text. It follows the lifecycle of
`diagnostics.jsonl`: `analyse` replaces it, `resolve` appends and continues the
`sequence`, and a run without `--profile` writes none. It is not part of the
contract and changes no replay key or byte of `analysis.json`.

Each line is a `provider-call-record-v1` object with sorted keys: `kind`,
`sequence` (0-based), `identity` (`request_id`, `family`, `attempt`,
`pass_index`, `children`), `request` (`model_profile`, `messages` as
`{role, content}` pairs for `system` then `user`, `max_completion_tokens`),
`request_sha256` (of the canonical JSON of `messages`), `outcome`, `response`
(`acquirer`, `content`, `finish_reason`, `input_tokens`, `output_tokens`,
`reasoning_tokens`, `transport_retries`, `calls`), `error`, `corrections`,
`timestamp` (UTC, ISO 8601) and `seconds`. `response` is null and `error` holds
the class name when the acquirer failed. For a two-step request the messages
are the stage prompt and `content` is the extract reply; the text of the
reason call is not kept. The file holds no key, header or endpoint, but it
holds the full prompt and reply, so treat it as sensitive as the inputs.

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

A profile that sets `structured_mode: reason_then_extract` (the default is
`single`) needs a second key. `two_step` lists the families whose profiles may
use the mode; each must also be in `families`, and the list may be empty:

```toml
families = ["fam-alpha", "fam-beta"]
two_step = ["fam-beta"]
```

Without a covering `two_step` family the run exits with code 2 before it reads the
secret. In this mode each request makes two model calls: a plain-text
reason call with no `response_format`, then an extract call that converts the
analysis into the strict schema. Both calls share the retries, the streaming cut
and the token accounting, and a replay file or `--record` file holds one line for
each call. A diagnostics line adds a `calls` list with an entry for each call;
its token counts and `transport_retries` are the sums of the two calls.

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

### What the bundle adds for risks

`analysis.json` holds `causal_factor_risks` (the verdicts of each causal factor)
and `risk_summary` (for each input risk: the factors that test it, the factors
the graph offers it, and whether it is untested; a risk the analysis put outside
the boundary or found not applicable is never untested). Each entry of
`handoff.scenario_facts` carries `fingerprints` and `tested_risks`. `validate` checks the scope,
the causal categories, the verdicts and the observables of the requirements and
reports the codes `scopes.missing`, `categories.unaccounted`,
`verdicts.inconsistent`, `verdicts.summary_mismatch` and `observables.mismatch`.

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
(`pytest_add_cli_args_test_selection` in `pyproject.toml`). No test carries the
marker now, because the v1 replay tests are gone. A mutant that survives needs a
unit test, or a reviewed entry as equivalent.

Run the 34 critical modules in batches: `scripts/mutation.sh <modules>` for each
batch, then `scripts/mutation_gate.py` with no argument to judge all 34 modules
from the saved results. Set `MUTMUT_MAX_CHILDREN=5` on a shared machine. The
result stays current until a commit touches `src`, `mutation`, `pyproject.toml`
or `uv.lock`; rerun the modules that commit touches.

```bash
MUTMUT_MAX_CHILDREN=5 scripts/mutation.sh asago_stpa.logic.cubes asago_stpa.pipeline.dag
uv run --frozen python scripts/mutation_gate.py
```

List a surviving mutant in `mutation/equivalent-mutants.toml` only when no test
can tell it from the original, and give the reason.

The gates write coverage data to `.coverage`, LCOV data to `lcov.info` and
mutants to `mutants/`. Run one gate at a time in a checkout, because every run
overwrites those files.

### Recorded cases

Each case under `tests/cases/` has `inputs/` and a `v2/` folder with the
recording of a live run and the files a replay writes. `tests/test_case_replays.py`
replays every case and compares each written file byte for byte; see
`tests/cases/README.md`. The other files in a case folder (`replay.jsonl`,
`analysis*.json`, `script.yaml`, `labels.yaml`, `expectations.yaml`) are records
of the v1 engine, and no test reads them. The tests of the pipeline use fake
acquirers with scripted replies and no recording.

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
that the fixtures do not record.

## Layout

| Path | Content |
| --- | --- |
| `src/asago_stpa/` | The package |
| `tests/` | Tests, which mirror the layout of `src/` |
| `src/asago_stpa/pipeline/` | The five stages, the runner and the stage design (`README.md`) |
| `tests/cases/` | Case inputs, and the v1 recordings kept as a record |
| `tests/fixtures/analysis/` | Published example bundles |
| `schema/` | The published JSON Schema |
| `scripts/` | Quality gates and development tools |
| `mutation/` | Reviewed equivalent mutants |
| `.github/workflows/` | Continuous integration |
