"""Semantic validation of an analysis bundle.

A document is trusted only after it passes seven checks, run in order. The
run stops at the first stage that fails, so a wrong version never reaches the
schema and a document the schema rejects never reaches the recomputation. The
last four checks recompute what the bundle states from its own snapshot:
references, the run status, the unavailable ids and the handoff.
"""

import json
from collections.abc import Callable, Iterable, Iterator
from importlib import resources
from pathlib import Path
from typing import Literal

from jsonschema import Draft202012Validator
from pydantic import BaseModel, ValidationError

from asago_stpa.logic.availability import unavailable_ids
from asago_stpa.logic.eligibility import build_handoff
from asago_stpa.logic.ledger_state import run_status
from asago_stpa.model.base import Frozen, references
from asago_stpa.model.bundle import SCHEMA_VERSION, AnalysisBundle
from asago_stpa.model.snapshot import TABLES, Snapshot, all_records

IssueCode = Literal[
    "schema.invalid",
    "schema.version",
    "reference.dangling",
    "run.mismatch",
    "availability.mismatch",
    "handoff.mismatch",
]

# A schema message can quote the whole value that failed, so it is cut here.
DETAIL_LIMIT = 200
SCHEMA_PATH = resources.files("asago_stpa") / "schema" / "stpa-analysis-v1.schema.json"
UNSORTED = "the ids are right, but each must appear once, in sorted order"


class ContractIssue(Frozen):
    """One way a document breaks the contract.

    `path` is the JSON pointer of the failing place in the document; the root
    is the empty string.
    """

    code: IssueCode
    path: str
    detail: str

    def describe(self) -> str:
        """The issue as one line: code, place and detail."""
        return f"{self.code} at {self.path or '(document)'}: {self.detail}"


Issues = tuple[ContractIssue, ...]


class ContractError(ValueError):
    """A document that breaks the contract; `issues` holds every issue of the
    first failing stage."""

    def __init__(self, issues: Issues) -> None:
        super().__init__("; ".join(item.describe() for item in issues))
        self.issues = issues


def one_issue(code: IssueCode, path: str, detail: str) -> Issues:
    return (ContractIssue(code=code, path=path, detail=detail),)


def pointer(parts: Iterable[object]) -> str:
    """The JSON pointer of a path of keys and indexes."""
    return "".join(
        "/" + str(part).replace("~", "~0").replace("/", "~1") for part in parts
    )


def clip(text: str, limit: int = DETAIL_LIMIT) -> str:
    """The text, cut to `limit` characters with an ellipsis when longer."""
    return text if len(text) <= limit else text[: limit - 3] + "..."


# Stage 1: the version.


def check_version(data: object) -> Issues:
    """The document must name the published schema version."""
    found = data.get("schema_version") if isinstance(data, dict) else None
    if found == SCHEMA_VERSION:
        return ()
    return one_issue(
        "schema.version",
        "/schema_version",
        f"expected {SCHEMA_VERSION!r}, found {found!r}",
    )


# Stage 2: the packaged schema.


def packaged_schema() -> dict:
    """The JSON Schema that ships inside the package."""
    return json.loads(SCHEMA_PATH.read_bytes())


def check_schema(data: object) -> Issues:
    """One issue per schema error, sorted by pointer and then by message."""
    errors = Draft202012Validator(packaged_schema()).iter_errors(data)
    found = sorted((pointer(error.absolute_path), error.message) for error in errors)
    return tuple(
        ContractIssue(code="schema.invalid", path=path, detail=clip(message))
        for path, message in found
    )


# Stage 3: the typed model, which holds the rules a schema cannot state.


def parse_bundle(data: object) -> AnalysisBundle | Issues:
    """The typed bundle, or one issue per error the model reports."""
    try:
        return AnalysisBundle.model_validate(data)
    except ValidationError as error:
        return tuple(
            ContractIssue(
                code="schema.invalid", path=pointer(item["loc"]), detail=item["msg"]
            )
            for item in error.errors()
        )


# Stage 4: references.


def held_ids(snap: Snapshot) -> frozenset[str]:
    """Every id a reference may name: the records and the input risks."""
    records = frozenset(record.id for record in all_records(snap))
    return records | frozenset(risk.risk_id for risk in snap.input.risks)


def reference_holders(snap: Snapshot) -> Iterator[tuple[str, str, BaseModel]]:
    """Every record and question that can name an id, as (pointer, label, item).

    Questions carry no id, so their label is their key.
    """
    for table, _ in TABLES:
        for index, record in enumerate(getattr(snap, table)):
            yield f"/snapshot/{table}/{index}", record.id, record
    for index, question in enumerate(snap.questions):
        yield f"/snapshot/questions/{index}", question.key.text(), question


def dangling_issues(
    held: frozenset[str], item: BaseModel, label: str, where: str
) -> Issues:
    """One issue for each id `item` names that `held` lacks."""
    return tuple(
        ContractIssue(
            code="reference.dangling",
            path=where,
            detail=f"{label}.{field} names {target}, which the snapshot does not hold",
        )
        for field, target in references(item)
        if target not in held
    )


def check_references(b: AnalysisBundle) -> Issues:
    """Every id that a record in any table or a question names must exist."""
    held = held_ids(b.snapshot)
    return tuple(
        found
        for where, label, item in reference_holders(b.snapshot)
        for found in dangling_issues(held, item, label, where)
    )


# Stage 5: the run status.


def check_run(b: AnalysisBundle) -> Issues:
    """The stated run status must equal the one the snapshot gives."""
    expected = run_status(b.snapshot)
    if b.run.status == expected:
        return ()
    return one_issue(
        "run.mismatch",
        "/run/status",
        f"run.status is {b.run.status!r}; the snapshot gives {expected!r}",
    )


# Stage 6: availability.


def availability_detail(stated: tuple[str, ...], expected: tuple[str, ...]) -> str:
    """What differs between the stated and the computed unavailable ids."""
    missing = sorted(set(expected) - set(stated))
    extra = sorted(set(stated) - set(expected))
    if not missing and not extra:
        return UNSORTED
    return f"missing {missing}; unexpected {extra}"


def check_unavailable(b: AnalysisBundle) -> Issues:
    """The stated unavailable ids must be the computed ones, sorted."""
    expected = tuple(sorted(unavailable_ids(b.snapshot)))
    if b.unavailable == expected:
        return ()
    return one_issue(
        "availability.mismatch",
        "/unavailable",
        availability_detail(b.unavailable, expected),
    )


# Stage 7: the handoff.


def first_unequal_index(left: tuple, right: tuple) -> int:
    """The first position where two tuples of one length differ."""
    return next(index for index in range(len(left)) if left[index] != right[index])


def value_difference(left: object, right: object, path: str) -> str:
    """The path of the first difference between two unequal values.

    Models and equal-length tuples recurse. Any other pair, including tuples
    of different length, differs as a whole at `path`.
    """
    if isinstance(left, BaseModel) and type(left) is type(right):
        return first_difference(left, right, path)
    if isinstance(left, tuple) and isinstance(right, tuple) and len(left) == len(right):
        index = first_unequal_index(left, right)
        return value_difference(left[index], right[index], f"{path}[{index}]")
    return path


def first_difference(a: BaseModel, b: BaseModel, path: str = "handoff") -> str:
    """The dotted path of the first field in which two models of one type
    differ, or `path` when they are equal."""
    for name in type(a).model_fields:
        left, right = getattr(a, name), getattr(b, name)
        if left != right:
            return value_difference(left, right, f"{path}.{name}")
    return path


def check_handoff(b: AnalysisBundle) -> Issues:
    """The stated handoff must equal the one the snapshot gives."""
    expected = build_handoff(b.snapshot, b.run.status)
    if b.handoff == expected:
        return ()
    return one_issue(
        "handoff.mismatch",
        "/handoff",
        f"{first_difference(b.handoff, expected)} differs from the handoff "
        "the snapshot gives",
    )


# The pipeline.

RAW_CHECKS = (check_version, check_schema)
BUNDLE_CHECKS = (check_references, check_run, check_unavailable, check_handoff)


def first_failure[T](checks: Iterable[Callable[[T], Issues]], subject: T) -> Issues:
    """The issues of the first check that reports any, else none."""
    for check in checks:
        found = check(subject)
        if found:
            return found
    return ()


def check_document(data: object) -> AnalysisBundle | Issues:
    """The bundle when every stage passes, else the issues of the first
    failing stage."""
    early = first_failure(RAW_CHECKS, data)
    if early:
        return early
    parsed = parse_bundle(data)
    if isinstance(parsed, tuple):
        return parsed
    late = first_failure(BUNDLE_CHECKS, parsed)
    return late if late else parsed


def validate_bundle(data: object) -> Issues:
    """The issues of the first failing stage, or none for a valid bundle.

    The stages run in order: version, schema, typed model, references, run
    status, unavailable ids and handoff.
    """
    checked = check_document(data)
    return checked if isinstance(checked, tuple) else ()


def load_bundle(path: Path) -> AnalysisBundle:
    """Read and validate a bundle file.

    The file is read as UTF-8 JSON. Raises `ContractError` when the document
    breaks the contract. A file that is not JSON raises `json.JSONDecodeError`
    and an unreadable one `OSError`.
    """
    checked = check_document(json.loads(path.read_bytes()))
    if isinstance(checked, tuple):
        raise ContractError(checked)
    return checked
