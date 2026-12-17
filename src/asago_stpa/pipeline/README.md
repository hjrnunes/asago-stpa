# The staged pipeline

Five forward-only stages turn a use case, risk cards and a tool catalog into the
tables of `stpa-analysis-v1`. A stage reads the frozen tables of earlier stages,
asks the model a bounded number of calls, validates the replies in code, and
writes its own tables. Once a stage freezes, no later stage edits its records.

## How a run goes

```text
initial snapshot (spans, tool elements)        stage 0, built by the caller
  -> stage1_purpose        1 call              FREEZE
  -> stage2_structure      2 calls             FREEZE
  -> stage3_process_models 2 calls/controller  FREEZE, checkpoint: open claim conflicts stop the run
  -> stage4_ucas           1 + N calls/action  FREEZE (N = stage4_votes, default 3)
  -> stage5_scenarios      1 call/UCA          FREEZE
```

`dag.run_pipeline(snap, acquirer, budgets, limits, observer, stages)` runs every
stage that has no freeze marker in `snap`. After each stage the runner

1. checks the freeze rule (`freeze.py`): the stage changed only its own tables,
   and the append-only tables kept their old records;
2. adds the request records of the stage's calls, sorted by request id;
3. writes a `DeterministicRun` with action `stage<N>_freeze`, the ids the stage
   produced and a digest of its tables;
4. asks the stage's checkpoint. Stage 3's checkpoint is `has_open_conflicts`; a
   true answer stops the run with `stopped="checkpoint"`.

The markers are how a run resumes. After `asago-stpa resolve` closes the
conflicts, `run_pipeline` on the resolved snapshot finds markers 1 to 3, skips
them and runs stage 4. On an unresolved snapshot it stops at stage 3 again and
asks nothing.

Other stops: `budget` (the request or token cap is spent; `budget_exhausted` is
set), `blocked` (a stage raised `StageBlocked`; an open question carries the
reason). A transport error or replay miss raises `PipelineAborted` with the last
frozen snapshot. `FreezeViolation` means a stage has a bug.

`status.run_status_of(snap)` is `incomplete` while stage 5 has no marker, a
question is unfinished, a claim conflict is open or a budget stopped the run; it
is `closed_with_unknowns` when any question ended `unknown`; else `closed`.

## The stage interface

```python
# pipeline/stage.py
StageFn = Callable[[Snapshot, StageContext], Awaitable[Snapshot]]


@dataclass(frozen=True)
class StageSpec:
    number: int  # 1..5
    name: str  # "stage1_purpose"
    run: StageFn
    checkpoint: Callable[[Snapshot], bool] | None = None
```

Each stage module defines `async def run(snap, ctx)` and exports `STAGE`.
`dag.STAGES` imports the five `STAGE` values, so you never edit `dag.py`.

`StageContext` holds `acquirer`, `meter`, `semaphore`, `limits` and `observer`.
Use `ctx.limits` for every bound (`max_losses`, `max_context_vars`,
`dedup_jaccard`, ...); do not hard-code them.

A stage is a pure function of the snapshot plus its model replies. It returns a
new snapshot and never touches `requests`, the freeze marker or the budget.

### Asking the model (`pipeline/calls.py`)

```python
call = Call(
    key=QuestionKey(action="stage3_process_model", subject="E-2"),
    system=...,
    user=...,
    output=Stage3ProcessModelOutput,
    subjects=("E-2",),
)
results = await gather_asks(ctx, calls, check=my_check)  # sorted by key
snap = record_calls(snap, results)  # Question + Answer rows
```

- `ask` validates the reply against the schema, then runs your `check(output) ->
  tuple[str, ...]` (the deterministic validators that should trigger a retry).
  Problems cause one correction call that lists them, then one fresh ask of the
  original prompt. After that the result has `output=None` and
  `reason="invalid_after_corrections: ..."`. `ask` never raises.
- `gather_asks` runs the calls concurrently behind `ctx.semaphore` and returns
  results sorted by `key.text()`. Always build records from that order.
- A result with `output=None` is a per-subject failure. Record it with
  `record_calls` (status `unknown`), emit a `coverage_gap` finding, and go on with
  the other subjects.
- The call family is `key.action`. Every family must appear in
  `schemas.STAGE_SCHEMAS`; the eight families exist already.

### Writing records

1. Sort the validated outputs by canonical key (never by completion order).
2. Allocate ids with `alloc.new_ids(snap, "Loss", n)` or `alloc.assign`.
3. Map temp ids to canonical ids, build the records, and add them with
   `model.snapshot.with_added`. Cite the answer in `derived_from`
   (`ProvenanceRef(kind="answer", ref="ANS-3", rev=0)`).
4. Write only the tables that `freeze.STAGE_TABLES` lists for your stage, plus
   `findings` and `deterministic_runs` (append-only).

Findings use a rule from `model/findings.py:RULES`. The pipeline registers the rules
for these cases: `purpose.cardinality_capped`, `purpose.scope_contradiction`,
`structure.tool_unbound`, `uca.gate_rejected`, `scenarios.uca_unanalysed`. Reuse
existing ones where they fit (`structure.feedback_undocumented`,
`uca.table_covering`, ...).

### Shared helpers

- `validators/common.py`: `normalise`, `tokens`, `jaccard`, `strip_articles`,
  `cluster` (greedy token-Jaccard grouping in input order), `union_ordered`,
  `unknown_refs`, `repeated`.
- `prompts/common.py`: `render_spans`, `render_risks`, `render_tools`.
- `status.py`: `completed_stages`, `run_status_of`, `coverage_rows`.

## How to add a stage's work

1. **Schema.** Edit your `schemas/s<N>.py`. Keep every model `Frozen`, with no
   field defaults (strict structured output needs every field required). Use
   `X | None` without a default for optional values. `tests/pipeline/test_schemas.py`
   checks this for all eight schemas.
2. **Prompt.** Write `prompts/s<N>.py`: functions that take the snapshot and
   return `system`, `user` strings, built from `prompts/common.py` blocks. Put the
   Handbook obligation checklist and the explicit instructions of the stage in the
   prompt text.
3. **Validators.** Write `validators/s<N>.py`: pure functions from a reply (and the
   frozen snapshot) to a tuple of problem strings, plus the consolidation steps
   (dedup, merge, caps). Return problems for anything the model can fix; apply
   deterministic merges silently and record them in the record's provenance.
4. **Stage.** Fill in `stages/s<N>_*.py`: build the calls, `gather_asks`,
   `record_calls`, validate, allocate ids, write records, run the deterministic
   `logic/` steps your stage owns, return the snapshot.
5. **Tests.** Add `tests/pipeline/test_s<N>_*.py` (and `tests/pipeline/s<N>_helpers.py`
   if you need fixtures). Use `helpers.FakeAcquirer` to script replies per question
   key; it can delay a key to force an out-of-order completion. Cover each
   failure case of the stage, the correction path, the per-subject
   failure path, and byte-equal output under reversed delays.

## Rules every stage follows

- Offline, deterministic tests only. Run at `-n 4` or less.
- Every function CRAP 10 or lower; aim for cyclomatic complexity 7 or lower.
  Check with `COVERAGE_FILE=/tmp/x uv run --frozen pytest tests/pipeline --cov=src/asago_stpa/pipeline --cov-branch --cov-report=lcov:/tmp/x.lcov`
  then `uv run --frozen crap4py src/asago_stpa/pipeline --lcov /tmp/x.lcov --max-crap 10`.
- No coverage or mutation pragmas in `src`; the gates refuse them.
- Bound every loop that could run until nothing changes with `for _ in range(bound)`.
- IDs, snapshot order and `analysis.json` bytes never depend on completion order.
- Conventional Commits; stage files by name; never push.

## Notes on the schemas

- There are eleven call families: `stage1_purpose`,
  `stage2_build_structure`, `stage2_review_structure`, `stage2_scope_structure`,
  `stage3_process_model`, `stage3_process_dynamics` (one call per controller after
  the process models: constraints, value orders and action transitions over the
  canonical `X-n` and `CA-n` ids; skipped for a controller with no action and
  fewer than two variables that list a domain),
  `stage3_coordination`, `stage4_select_context`, `stage4_judge_action`,
  `stage5_uca_analysis`, `stage5_risk_attribution`. Corrections reuse the schema of their call.
- A reference field (`RefStr`) names a temp id of the same reply or the canonical
  id of a frozen record. The stage maps temp ids to canonical ids.
- Fields the model needs beyond the stage outputs are added: `BeliefOut.category`,
  `BeliefUpdateOut.flow_ref`. `Stage2ReviewOutput.information_items` carry no
  `describes` list because variables arrive in stage 3. Stage 2 writes
  `describes=()`; stage 3 does not edit a frozen item. An item reaches a variable
  through the belief update.
