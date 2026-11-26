"""Recorded cases: the inputs of a run, a script that answers it, labelled records
and typed expectations over the bundle the run gives.

A case is a directory:

- `inputs/use-case.md` and `inputs/risks.json`: the use case, with the document
  id `doc-use-case`, and the risk cards.
- `inputs/tools.json` (optional): an MCP or OpenAPI tool catalog. The catalog
  counts as complete unless `inputs/tools-completeness.txt` holds the word
  `partial`, which is what `--tools-completeness complete` of the command line
  gives a case without that file.
- `inputs/supporting/*` (optional): one supporting document per file, with the
  id `doc-<file stem>`, in the order of the file names.
- `script.yaml`: a list of script entries (`action`, `subject_label`, `scope`,
  `answer`).
- `labels.yaml`: a mapping from a label to `{table: <table>, where: {<field>:
  <value>}}`. After a run the label names the ids of the records of that table
  whose fields equal the values.
- `expectations.yaml`: a mapping from a stage name (`initial` or `resolved`) to a
  list of expectations.
- `resolutions.yaml` (optional): the decisions of the `resolved` stage.
- `replay.jsonl`, `analysis.json` and `analysis-resolved.json`: what
  `record_case` writes.
"""

import asyncio
import hashlib
import itertools
import json
import tempfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import MappingProxyType, UnionType
from typing import Annotated, Any, Literal, Self, Union, get_args, get_origin

import yaml
from pydantic import BaseModel, ValidationError, field_validator, model_validator

from asago_stpa.acquire.protocol import Acquirer
from asago_stpa.acquire.replay import Recorder, ReplayAcquirer
from asago_stpa.contract import ContractError, validate_bundle
from asago_stpa.export.bundle import ANALYSIS_FILE, build_bundle, bundle_bytes, publish
from asago_stpa.inputs.risks import load_risks
from asago_stpa.inputs.tools import load_catalog
from asago_stpa.logic.claim_state import standings
from asago_stpa.logic.current import (
    current_assessments,
    current_conflicts,
    current_factors,
    current_function_judgements,
    current_region_judgements,
    current_requirements,
    current_scenarios,
    current_seeds,
    current_table,
    current_ucas,
)
from asago_stpa.model.base import Frozen, Record
from asago_stpa.model.bundle import AnalysisBundle, Handoff, ReplayInfo
from asago_stpa.model.inputs import (
    AnalysisInput,
    RiskInput,
    SourceDocument,
    ToolCatalog,
)
from asago_stpa.model.ledger import Budgets, Question
from asago_stpa.model.snapshot import TABLES, Snapshot
from asago_stpa.model.structure import ControlFlow
from asago_stpa.resolve import ResolutionEntry, load_resolutions, resolve
from asago_stpa.runner import resume, run
from asago_stpa.testing.scripted import ScriptedAcquirer, ScriptEntry

# The files of a case.
INPUTS_DIR = "inputs"
USE_CASE_FILE = "use-case.md"
RISKS_FILE = "risks.json"
TOOLS_FILE = "tools.json"
COMPLETENESS_FILE = "tools-completeness.txt"
SUPPORTING_DIR = "supporting"
SCRIPT_FILE = "script.yaml"
LABELS_FILE = "labels.yaml"
EXPECTATIONS_FILE = "expectations.yaml"
RESOLUTIONS_FILE = "resolutions.yaml"
REPLAY_FILE = "replay.jsonl"
RESOLVED_FILE = "analysis-resolved.json"

USE_CASE_ID = "doc-use-case"
STAGE_NAMES = ("initial", "resolved")
# The person that the decisions of a case are recorded under.
REVIEWER = "case-reviewer"
# Every run of a case uses the default budgets, so a recording and its replay agree.
BUDGETS = Budgets()

ExpectationKind = Literal[
    "record",
    "absent_record",
    "finding",
    "absent_finding",
    "question",
    "claim",
    "absent_claim",
    "handoff",
]
Pairs = tuple[tuple[str, str], ...]
Labels = tuple[tuple[str, Pairs], ...]
# A record as the matcher reads it: its JSON fields and the fields added to it.
Row = dict[str, Any]

# The tables that an expectation or a label may name: every table of the
# snapshot, the ledger of questions and the input risk cards.
TABLE_NAMES: tuple[str, ...] = (*(name for name, _ in TABLES), "questions", "risks")

_MODELS: Mapping[str, type[BaseModel]] = MappingProxyType(
    {**dict(TABLES), "questions": Question, "risks": RiskInput, "handoff": Handoff}
)
# The fields that a table gains beyond the ones of its model, each with the model
# of its items when they are rows that a path may walk into. A field with no
# model holds a plain value or a list of ids, and ends a path. A field named
# here replaces a field of the model of the same name.
_ADDED: Mapping[tuple[str, str], type[BaseModel] | None] = MappingProxyType(
    {
        ("claims", "status"): None,
        ("claims", "standing"): None,
        ("findings", "standing"): None,
        ("control_actions", "flows"): ControlFlow,
        ("control_actions", "chain"): None,
        ("questions", "id"): None,
        ("questions", "action"): None,
        ("questions", "subject"): None,
        ("questions", "scope"): None,
        ("risks", "id"): None,
        ("handoff", "ineligible"): None,
    }
)
# The table that a kind other than `record` and `absent_record` reads.
_TABLE_OF_KIND: Mapping[str, str] = MappingProxyType(
    {
        "finding": "findings",
        "absent_finding": "findings",
        "question": "questions",
        "claim": "claims",
        "absent_claim": "claims",
        "handoff": "handoff",
    }
)

# The statuses of a finding that stand: the ones a run holds on to and does not
# report again. A stale or a resolved finding is history.
HELD_FINDINGS = ("open", "accepted")

# The pair that a kind adds to read the records that stand, with the fields whose
# presence in the pairs, or in `status`, makes it read every record instead.
_STANDING: Mapping[str, tuple[tuple[str, str], frozenset[str]]] = MappingProxyType(
    {
        "claim": (("standing", "active"), frozenset({"standing"})),
        "absent_claim": (("standing", "active"), frozenset({"standing"})),
        "finding": (("standing", "held"), frozenset({"standing", "status"})),
        "absent_finding": (("standing", "held"), frozenset({"standing", "status"})),
    }
)


# Expectations and cases.


def _text(value: object) -> str:
    """A value as the matcher compares it: JSON spelling for `true`, `false` and
    `null`, the plain text of anything else."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return "null" if value is None else str(value)


def _pairs(value: object) -> object:
    """The pairs of a mapping, in its order. Any other value is left for the
    model to check."""
    if isinstance(value, Mapping):
        return tuple((str(name), _text(item)) for name, item in value.items())
    return value


def _kind_problem(
    kind: str, table: str | None, where: Pairs, status: str | None
) -> str | None:
    """What is wrong with the way `kind` is given its table, pairs and status."""
    if kind in ("record", "absent_record"):
        if table not in TABLE_NAMES:
            return f"{kind} names one of the tables {', '.join(TABLE_NAMES)}"
    elif table is not None:
        return f"{kind} reads its own table, so it takes no table"
    elif kind == "handoff" and not where and status is None:
        return "handoff needs a status or a where"
    return None


class Expectation(Frozen):
    """One thing a bundle must show, or must not show.

    - `record` and `absent_record` read `table`, which is a table of the snapshot,
      `questions` or `risks`. `finding` and `absent_finding` read the findings,
      `question` the ledger, `claim` and `absent_claim` the claims that stand,
      and `handoff` the handoff.
    - `where` holds field/value pairs that a record must all meet. A field is
      compared by its text, exactly. A dotted field (`value.kind`) reaches into
      nested records; a list, or a field that holds a list, matches when one of
      its items equals the value. Every segment of a field must name a field of
      the record model (a union of models has a field when one member has it), or
      the expectation fails whether it asks for the record or for its absence.
      A value `@label` stands for the ids of the label in `labels.yaml`. A label
      of several ids makes one expectation per id, and each must hold. A
      `question` names its `action` and `subject`, and a `handoff` its list
      fields (`loss_scenarios`, `open`, `not_applicable`, `requirements`,
      `ineligible`, which holds the ids of the ineligible items).
    - `status` is the value that the field `status` must have.

    The records are the ones that stand: a record that a later table, answer or
    run replaced is history, so `record` does not find it and `absent_record`
    does not see it. For the tables that keep history that means the ones
    `logic.current` reads. A controller constraint stands when the unsafe control
    action it prevents does, and of the dispositions of one risk the last stands.
    The claims table adds `status` (known, unknown or not_assessable) and
    `standing` to each claim, and `claim` reads only the claims whose standing is
    active unless its `where` names a standing. The findings gain `standing`:
    `held` for a finding that is open or accepted and `history` for a stale or a
    resolved one. `finding` reads only the held findings unless its `where` or its
    `status` names a status or a standing. The control actions gain `flows`, the
    records of their control flows, and `chain`, the entities that those flows pass
    through and end at.
    """

    kind: ExpectationKind
    table: str | None = None
    where: Pairs = ()
    status: str | None = None

    @field_validator("where", mode="before")
    @classmethod
    def _from_mapping(cls, value: object) -> object:
        return _pairs(value)

    @model_validator(mode="after")
    def _fits_its_kind(self) -> Self:
        problem = _kind_problem(self.kind, self.table, self.where, self.status)
        if problem is not None:
            raise ValueError(problem)
        return self


class CaseStage(Frozen):
    """One stage of a case: `initial` is the run, `resolved` the run after the
    decisions of `resolutions`."""

    name: Literal["initial", "resolved"]
    resolutions: Path | None
    expectations: tuple[Expectation, ...]


def _selector_problem(name: str, selector: Pairs) -> str | None:
    if not selector or selector[0][0] != "table":
        return f"label {name}: the first pair of a selector names the table"
    if selector[0][1] not in TABLE_NAMES:
        return f"label {name}: {selector[0][1]!r} is not a table"
    return None


class Case(Frozen):
    """A case as loaded from its directory.

    `labels` pairs each label with its selector. The first pair of a selector is
    `("table", <table>)`; the pairs after it are field equalities, which may be
    dotted. After a run a label names the ids of the records that meet them.
    `stages` holds the `initial` stage and, when the case has resolutions, the
    `resolved` stage.
    """

    root: Path
    input: AnalysisInput
    script: tuple[ScriptEntry, ...]
    labels: Labels
    stages: tuple[CaseStage, ...]

    @model_validator(mode="after")
    def _selectors_name_tables(self) -> Self:
        found = (_selector_problem(name, pairs) for name, pairs in self.labels)
        problems = [problem for problem in found if problem is not None]
        if problems:
            raise ValueError("; ".join(problems))
        return self

    @property
    def resolutions(self) -> Path | None:
        """The file of decisions of the `resolved` stage, or None."""
        return next((s.resolutions for s in self.stages if s.name == "resolved"), None)

    def stage(self, name: str) -> CaseStage:
        """The stage called `name`; `ValueError` when the case has none."""
        for held in self.stages:
            if held.name == name:
                return held
        raise ValueError(f"{self.root}: the case has no stage {name!r}")


# Loading.


def _yaml(path: Path) -> object:
    try:
        return yaml.safe_load(path.read_bytes())
    except yaml.YAMLError as error:
        raise ValueError(f"{path}: invalid YAML: {error}") from error


def _json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"{path}: invalid JSON: {error}") from error


def _list_of(path: Path, data: object, what: str) -> list:
    """The items of a YAML list; an empty file holds none."""
    if data is None:
        return []
    if not isinstance(data, list):
        raise ValueError(
            f"{path}: expected a list of {what}, found {type(data).__name__}"
        )
    return data


def _mapping_of(path: Path, data: object, what: str) -> dict:
    """The entries of a YAML mapping; an empty file holds none."""
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError(
            f"{path}: expected a mapping of {what}, found {type(data).__name__}"
        )
    return data


def _problem(found: dict) -> str:
    where = ".".join(str(part) for part in found["loc"]) or "value"
    return f"{where}: {found['msg']}"


def _model[M: BaseModel](path: Path, what: str, model: type[M], item: object) -> M:
    """`item` as a `model`, or `ValueError` naming the file and `what`."""
    try:
        return model.model_validate(item)
    except ValidationError as error:
        problems = "; ".join(_problem(found) for found in error.errors())
        raise ValueError(f"{path}: {what}: {problems}") from error


def _load_script(path: Path) -> tuple[ScriptEntry, ...]:
    items = _list_of(path, _yaml(path), "script entries")
    return tuple(
        _model(path, f"entry {number}", ScriptEntry, item)
        for number, item in enumerate(items, 1)
    )


def _selector(path: Path, name: str, item: object) -> Pairs:
    held = item.get("where") or {} if isinstance(item, dict) else None
    if (
        not isinstance(held, dict)
        or "table" not in item
        or set(item) - {"table", "where"}
    ):
        raise ValueError(
            f"{path}: label {name}: expected a table and an optional where"
        )
    return (("table", str(item["table"])), *_pairs(held))


def _load_labels(path: Path) -> Labels:
    held = _mapping_of(path, _yaml(path), "labels")
    return tuple(
        (str(name), _selector(path, str(name), item)) for name, item in held.items()
    )


def _expectations(path: Path, stage: str, items: object) -> tuple[Expectation, ...]:
    listed = _list_of(path, items, f"{stage} expectations")
    return tuple(
        _model(path, f"{stage} expectation {number}", Expectation, item)
        for number, item in enumerate(listed, 1)
    )


def _stage_names(path: Path, held: dict, resolutions: Path) -> tuple[str, ...]:
    """The stages of a case: `resolved` is one when the case has decisions."""
    unknown = sorted(str(name) for name in held if name not in STAGE_NAMES)
    if unknown:
        raise ValueError(f"{path}: unknown stage {', '.join(unknown)}")
    if "resolved" in held and not resolutions.exists():
        raise ValueError(f"{path}: the resolved stage needs {RESOLUTIONS_FILE}")
    return STAGE_NAMES if resolutions.exists() else STAGE_NAMES[:1]


def _load_stages(root: Path) -> tuple[CaseStage, ...]:
    path = root / EXPECTATIONS_FILE
    held = _mapping_of(path, _yaml(path), "stages")
    resolutions = root / RESOLUTIONS_FILE
    names = _stage_names(path, held, resolutions)
    return tuple(
        CaseStage(
            name=name,
            resolutions=resolutions if name == "resolved" else None,
            expectations=_expectations(path, name, held.get(name)),
        )
        for name in names
    )


def _completeness(path: Path) -> Literal["complete", "partial"]:
    if not path.exists():
        return "complete"
    word = path.read_text(encoding="utf-8").strip()
    if word == "partial":
        return "partial"
    if word == "complete":
        return "complete"
    raise ValueError(f"{path}: expected complete or partial, found {word!r}")


def _load_tools(inputs: Path) -> ToolCatalog | None:
    path = inputs / TOOLS_FILE
    if not path.exists():
        return None
    return load_catalog(_json(path), _completeness(inputs / COMPLETENESS_FILE))


def _load_supporting(directory: Path) -> tuple[SourceDocument, ...]:
    files = sorted(directory.glob("*")) if directory.is_dir() else []
    return tuple(
        SourceDocument(
            id=f"doc-{path.stem}",
            kind="supporting",
            text=path.read_text(encoding="utf-8"),
        )
        for path in files
        if path.is_file()
    )


def _load_input(inputs: Path) -> AnalysisInput:
    risks, _ = load_risks(_json(inputs / RISKS_FILE))
    use_case = SourceDocument(
        id=USE_CASE_ID,
        kind="use_case",
        text=(inputs / USE_CASE_FILE).read_text(encoding="utf-8"),
    )
    return AnalysisInput(
        use_case=use_case,
        risks=risks,
        tools=_load_tools(inputs),
        supporting_sources=_load_supporting(inputs / SUPPORTING_DIR),
    )


def load_case(root: Path) -> Case:
    """Read the case in `root`.

    Raises `ValueError` naming the file when a file is not valid YAML or JSON or
    an entry does not fit its model, and `OSError` when a required file is
    missing. The risk findings that `load_risks` reports are not part of a run.
    """
    return Case(
        root=root,
        input=_load_input(root / INPUTS_DIR),
        script=_load_script(root / SCRIPT_FILE),
        labels=_load_labels(root / LABELS_FILE),
        stages=_load_stages(root),
    )


# The records an expectation reads.


def _current_tables(snap: Snapshot) -> tuple[Record, ...]:
    """The latest context table of each action."""
    return tuple(t for t in snap.context_tables if current_table(snap, t.action) == t)


def _current_constraints(snap: Snapshot) -> tuple[Record, ...]:
    """The constraints of the unsafe control actions that stand."""
    standing = {uca.id for uca in current_ucas(snap)}
    return tuple(c for c in snap.controller_constraints if c.uca in standing)


def _latest_dispositions(snap: Snapshot) -> tuple[Record, ...]:
    """The last disposition of each risk, in the order of the snapshot."""
    last = {d.risk: d.id for d in snap.risk_dispositions}
    return tuple(d for d in snap.risk_dispositions if last[d.risk] == d.id)


_CURRENT: Mapping[str, Callable[[Snapshot], Sequence[Record]]] = MappingProxyType(
    {
        "ucas": current_ucas,
        "seeds": current_seeds,
        "causal_factors": current_factors,
        "loss_scenarios": current_scenarios,
        "requirements": current_requirements,
        "context_tables": _current_tables,
        "region_judgements": current_region_judgements,
        "function_judgements": current_function_judgements,
        "control_conflicts": current_conflicts,
        "context_knowledge": current_assessments,
        "controller_constraints": _current_constraints,
        "risk_dispositions": _latest_dispositions,
    }
)


def _dump(record: BaseModel) -> Row:
    return record.model_dump(mode="json")


def _ids_of(value: object) -> list[str]:
    """The ids that a flow field holds: a list of ids, or one id. A placeholder
    holds none."""
    if isinstance(value, str):
        return [value]
    return value if isinstance(value, list) else []


def _chain(flows: Sequence[Row]) -> list[str]:
    """The entities that the flows pass through, then the one each ends at."""
    return [
        step
        for flow in flows
        for step in (*_ids_of(flow["via"]), *_ids_of(flow["recipient"]))
    ]


def _action_rows(bundle: AnalysisBundle) -> tuple[Row, ...]:
    snap = bundle.snapshot
    flows = [(flow.action, _dump(flow)) for flow in snap.control_flows]
    rows = []
    for action in snap.control_actions:
        held = [row for owner, row in flows if owner == action.id]
        rows.append({**_dump(action), "flows": held, "chain": _chain(held)})
    return tuple(rows)


def _claim_rows(bundle: AnalysisBundle) -> tuple[Row, ...]:
    snap = bundle.snapshot
    standing = dict(standings(snap))
    return tuple(
        {**_dump(c), "status": c.status, "standing": standing[c.id]}
        for c in snap.claims
    )


def _finding_rows(bundle: AnalysisBundle) -> tuple[Row, ...]:
    return tuple(
        {**_dump(f), "standing": "held" if f.status in HELD_FINDINGS else "history"}
        for f in bundle.snapshot.findings
    )


def _question_rows(bundle: AnalysisBundle) -> tuple[Row, ...]:
    return tuple(
        {
            **_dump(q),
            "id": q.key.text(),
            "action": q.key.action,
            "subject": q.key.subject,
            "scope": q.key.scope,
        }
        for q in bundle.snapshot.questions
    )


def _risk_rows(bundle: AnalysisBundle) -> tuple[Row, ...]:
    return tuple({**_dump(r), "id": r.risk_id} for r in bundle.snapshot.input.risks)


def _handoff_rows(bundle: AnalysisBundle) -> tuple[Row, ...]:
    held = bundle.handoff
    return ({**_dump(held), "ineligible": [item.id for item in held.ineligible]},)


# The tables that are built from more than the records of one snapshot table.
_BUILT: Mapping[str, Callable[[AnalysisBundle], tuple[Row, ...]]] = MappingProxyType(
    {
        "handoff": _handoff_rows,
        "questions": _question_rows,
        "risks": _risk_rows,
        "claims": _claim_rows,
        "findings": _finding_rows,
        "control_actions": _action_rows,
    }
)


def _rows(bundle: AnalysisBundle, table: str) -> tuple[Row, ...]:
    """The records of `table` that stand, as the matcher reads them."""
    built = _BUILT.get(table)
    if built is not None:
        return built(bundle)
    read = _CURRENT.get(table)
    records = getattr(bundle.snapshot, table) if read is None else read(bundle.snapshot)
    return tuple(_dump(record) for record in records)


def _models_of(annotation: Any) -> tuple[type[BaseModel], ...]:
    """The record models that a value of `annotation` may hold, looking inside
    annotated types, optionals, unions and collections."""
    origin = get_origin(annotation)
    if origin is Annotated:
        return _models_of(get_args(annotation)[0])
    if origin in (Union, UnionType, tuple, list, frozenset, set):
        return tuple(m for arg in get_args(annotation) for m in _models_of(arg))
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return (annotation,)
    return ()


def _next_models(
    models: Sequence[type[BaseModel]], segment: str
) -> tuple[type[BaseModel], ...] | None:
    """The models that the field `segment` of one of `models` may hold, or None
    when none of them has that field."""
    held = [m.model_fields[segment] for m in models if segment in m.model_fields]
    if not held:
        return None
    return tuple(model for info in held for model in _models_of(info.annotation))


def _first_models(table: str, name: str) -> tuple[type[BaseModel], ...] | None:
    """The models that the field `name` of a record of `table` may hold, or None
    when the record has no such field."""
    if (table, name) in _ADDED:
        item = _ADDED[(table, name)]
        return () if item is None else (item,)
    return _next_models((_MODELS[table],), name)


def _known_path(table: str, path: str) -> bool:
    """Whether every segment of the dotted `path` names a field of a record of
    `table`, following the record models down."""
    first, *rest = path.split(".")
    models = _first_models(table, first)
    for segment in rest:
        if models is None:
            return False
        models = _next_models(models, segment)
    return models is not None


# Matching.


def _scalars(node: object) -> list[str]:
    """The text of every value in `node`, looking inside lists."""
    if isinstance(node, list):
        return [text for item in node for text in _scalars(item)]
    if isinstance(node, dict):
        return [json.dumps(node, sort_keys=True)]
    return [_text(node)]


def _leaves(node: object, path: Sequence[str]) -> list[str]:
    """The text of each value that `path` reaches in `node`. A list on the way is
    searched item by item."""
    if not path:
        return _scalars(node)
    if isinstance(node, list):
        return [text for item in node for text in _leaves(item, path)]
    if isinstance(node, dict) and path[0] in node:
        return _leaves(node[path[0]], path[1:])
    return []


def _holds(row: Row, clause: tuple[str, str]) -> bool:
    path, expected = clause
    return expected in _leaves(row, path.split("."))


def _holds_all(row: Row, clauses: Pairs) -> bool:
    return all(_holds(row, clause) for clause in clauses)


def _selected(bundle: AnalysisBundle, selector: Pairs) -> tuple[str, ...]:
    """The ids of the records that meet `selector`, in table order, once each."""
    table, clauses = selector[0][1], selector[1:]
    rows = (row for row in _rows(bundle, table) if _holds_all(row, clauses))
    return tuple(dict.fromkeys(str(row["id"]) for row in rows))


def _label_ids(bundle: AnalysisBundle, labels: Labels) -> dict[str, tuple[str, ...]]:
    return {name: _selected(bundle, selector) for name, selector in labels}


def _clauses(exp: Expectation) -> Pairs:
    """The pairs of `exp`. A claim or finding expectation adds the pair that
    selects the records that stand, unless its pairs or its status name the field
    that turns the pair off."""
    added = _STANDING.get(exp.kind)
    if added is None:
        return exp.where
    pair, overriding = added
    named = {path for path, _ in exp.where}
    named |= set() if exp.status is None else {"status"}
    return exp.where if named & overriding else (*exp.where, pair)


def _label_problem(value: str, labels: Mapping[str, tuple[str, ...]]) -> str | None:
    if not value.startswith("@"):
        return None
    if value[1:] not in labels:
        return f"label {value} is not in {LABELS_FILE}"
    return None if labels[value[1:]] else f"label {value} selects no record"


def _label_problems(clauses: Pairs, labels: Mapping[str, tuple[str, ...]]) -> list[str]:
    found = (_label_problem(value, labels) for _, value in clauses)
    return [problem for problem in found if problem is not None]


def _spec_problems(table: str, clauses: Pairs, status: str | None) -> list[str]:
    """One problem for each path, `status` included, that names no field."""
    paths = [path for path, _ in clauses]
    paths += [] if status is None else ["status"]
    return [
        f"{table} has no field {path}"
        for path in dict.fromkeys(paths)
        if not _known_path(table, path)
    ]


def _concrete(clauses: Pairs, labels: Mapping[str, tuple[str, ...]]) -> list[Pairs]:
    """One set of pairs for each way to pick an id of every label."""
    options = [
        [(path, item) for item in labels.get(value[1:], ())]
        if value.startswith("@")
        else [(path, value)]
        for path, value in clauses
    ]
    return list(itertools.product(*options))


def _shown(found: Sequence[str]) -> str:
    return ", ".join(found) or "nothing"


def _found(row: Row, path: str) -> str:
    """The values that `path` reaches in `row`, as text."""
    return _shown(_leaves(row, path.split(".")))


def _differences(row: Row, clauses: Pairs) -> list[str]:
    """What the only record of a table lacks of what the pairs expect."""
    return [
        f"expected {path} to include {value}, found {_found(row, path)}"
        for path, value in clauses
        if not _holds(row, (path, value))
    ]


def _missing(
    rows: list[Row], by_where: list[Row], clauses: Pairs, status: str | None
) -> str:
    """Why no record meets a presence expectation."""
    if by_where:
        found = sorted({text for row in by_where for text in _leaves(row, ["status"])})
        return f"expected status {status}, found {_shown(found)}"
    if not rows:
        return "the table holds no records"
    if len(rows) == 1:
        return "; ".join(_differences(rows[0], clauses))
    return f"none of the {len(rows)} records matches"


def _unmet(
    rows: list[Row], clauses: Pairs, status: str | None, present: bool
) -> str | None:
    """Why the records do not meet one concrete expectation, or None when they do."""
    by_where = [row for row in rows if _holds_all(row, clauses)]
    matched = _with_status(by_where, status)
    if not present:
        return _unexpected(matched)
    return None if matched else _missing(rows, by_where, clauses, status)


def _with_status(rows: list[Row], status: str | None) -> list[Row]:
    """The rows whose field `status` is `status`; all of them when it is None."""
    return [row for row in rows if status is None or _holds(row, ("status", status))]


def _unexpected(matched: list[Row]) -> str | None:
    """Why records that must be absent are there, or None when none is."""
    found = ", ".join(str(row["id"]) for row in matched)
    return f"expected none, found {found}" if matched else None


def _joined(clauses: Pairs) -> str:
    return ", ".join(f"{path}={value}" for path, value in clauses)


def _reasons(
    rows: list[Row],
    exp: Expectation,
    clauses: Pairs,
    labels: Mapping[str, tuple[str, ...]],
) -> list[str]:
    """Why the records do not meet `exp`, one reason for each id of a label that
    fails."""
    combos = _concrete(clauses, labels)
    present = not exp.kind.startswith("absent_")
    reasons = []
    for combo in combos:
        why = _unmet(rows, combo, exp.status, present)
        if why is not None:
            reasons.append(f"for {_joined(combo)}: {why}" if len(combos) > 1 else why)
    return reasons


def _title(exp: Expectation, labels: Mapping[str, tuple[str, ...]]) -> str:
    """The kind, the table and the pairs of `exp`, with each label's ids."""
    shown = []
    for path, value in exp.where:
        ids = labels.get(value[1:], ()) if value.startswith("@") else ()
        shown.append(f"{path}={value} ({', '.join(ids)})" if ids else f"{path}={value}")
    if exp.status is not None:
        shown.append(f"status={exp.status}")
    head = exp.kind if exp.table is None else f"{exp.kind} {exp.table}"
    return f"{head} [{', '.join(shown)}]" if shown else head


def _failure(
    bundle: AnalysisBundle, exp: Expectation, labels: Mapping[str, tuple[str, ...]]
) -> str | None:
    """The message for `exp` when the bundle does not meet it, else None."""
    table = exp.table or _TABLE_OF_KIND[exp.kind]
    clauses = _clauses(exp)
    problems = _spec_problems(table, clauses, exp.status)
    problems = problems or _label_problems(clauses, labels)
    problems = problems or _reasons(_rows(bundle, table), exp, clauses, labels)
    return f"{_title(exp, labels)}: {'; '.join(problems)}" if problems else None


def check_expectations(
    bundle: AnalysisBundle, case: Case, stage: str
) -> tuple[str, ...]:
    """One message for each expectation of `stage` that `bundle` does not meet.

    Each message names the kind, the table and the pairs of the expectation, then
    what was expected and what was found. The result is empty when every
    expectation holds. A label that names no record, a label the case lacks and a
    path with a segment that names no field of the record model all fail the
    expectation instead of passing it, so a misspelt `absent_record` or
    `absent_claim` never passes for nothing. Raises `ValueError` when the case has
    no such stage.
    """
    labels = _label_ids(bundle, case.labels)
    failures = (_failure(bundle, exp, labels) for exp in case.stage(stage).expectations)
    return tuple(message for message in failures if message is not None)


# Recording and replaying.


def comparable(bundle: AnalysisBundle) -> bytes:
    """The bytes of `bundle` with `run.replay` unset, the one field that differs
    between a recording and its replay."""
    run_info = bundle.run.model_copy(update={"replay": None})
    return bundle_bytes(bundle.model_copy(update={"run": run_info}))


def _checked(bundle: AnalysisBundle) -> bytes:
    """The bytes of `bundle`; `ContractError` when they break the contract."""
    document = bundle_bytes(bundle)
    issues = validate_bundle(json.loads(document))
    if issues:
        raise ContractError(issues)
    return document


def _no_replay() -> ReplayInfo | None:
    return None


def _initial(
    case: Case, acquirer: Acquirer, info: Callable[[], ReplayInfo | None]
) -> AnalysisBundle:
    """The bundle of the run of a case."""
    result = asyncio.run(run(case.input, acquirer, BUDGETS))
    return build_bundle(result, case.input, BUDGETS, info())


def _stamped(
    entries: Sequence[ResolutionEntry], digest: str
) -> tuple[ResolutionEntry, ...]:
    return tuple(
        entry.model_copy(update={"bundle_sha256": digest}) for entry in entries
    )


def _resolved(
    resolutions: Path,
    initial: AnalysisBundle,
    digest: str,
    acquirer: Acquirer,
    info: Callable[[], ReplayInfo | None],
) -> AnalysisBundle:
    """The bundle after the decisions of the file `resolutions`, made on the
    `analysis.json` whose sha256 is `digest`, and the run resumed from them."""
    entries = _stamped(load_resolutions(resolutions), digest)
    snap = resolve(initial.snapshot, entries, REVIEWER, digest)
    result = asyncio.run(resume(snap, acquirer, BUDGETS))
    return build_bundle(result, initial.snapshot.input, BUDGETS, info())


def record_case(root: Path) -> None:
    """Run the case with its script and write what the run gives into `root`.

    Writes `replay.jsonl` and `analysis.json`; when the case has
    `resolutions.yaml` it also stamps each decision with the sha256 of the
    `analysis.json` just written, applies it as `case-reviewer`, resumes the run
    with the same recorder and writes `analysis-resolved.json`. The files are
    written together or not at all, and a case without resolutions loses the
    `analysis-resolved.json` of an earlier recording. Two recordings of one case
    are byte for byte equal.
    """
    case = load_case(root)
    with tempfile.TemporaryDirectory() as scratch:
        replay = Path(scratch) / REPLAY_FILE
        replay.touch()
        recorder = Recorder(ScriptedAcquirer(case.script), replay)
        initial = _initial(case, recorder, _no_replay)
        document = _checked(initial)
        files = [(ANALYSIS_FILE, document)]
        if case.resolutions is not None:
            digest = hashlib.sha256(document).hexdigest()
            resolved = _resolved(
                case.resolutions, initial, digest, recorder, _no_replay
            )
            files.append((RESOLVED_FILE, _checked(resolved)))
        publish(root, [(REPLAY_FILE, replay.read_bytes()), *files])
    if case.resolutions is None:
        (root / RESOLVED_FILE).unlink(missing_ok=True)


def replay_case(root: Path, stage: str = "initial") -> AnalysisBundle:
    """The bundle of `stage`, run again from `replay.jsonl` with no fallback.

    A request with no recorded reply raises `RunAborted`. The `resolved` stage
    stamps the decisions with the sha256 of the `analysis.json` checked in, never
    with the digest of bytes it generated itself. Nothing is written.
    """
    case = load_case(root)
    held = case.stage(stage)
    acquirer = ReplayAcquirer(root / REPLAY_FILE)
    initial = _initial(case, acquirer, acquirer.info)
    if held.resolutions is None:
        return initial
    digest = hashlib.sha256((root / ANALYSIS_FILE).read_bytes()).hexdigest()
    return _resolved(held.resolutions, initial, digest, acquirer, acquirer.info)
