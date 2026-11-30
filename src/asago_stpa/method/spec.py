"""The action spec: one frozen value that describes one action of the method.

A spec holds data (names, citations, the question template path, the answer
schema, what the action creates) and three functions (`enumerate`,
`consequence` and the optional `choices`). The digest covers the data and the
question template; it never covers the functions.
"""

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from asago_stpa.delta import CandidateDelta
from asago_stpa.method.replies import AnswerSchema
from asago_stpa.model.base import Frozen, QuestionDeps
from asago_stpa.model.snapshot import Snapshot

StepName = Literal[
    "define_purpose",
    "model_control_structure",
    "identify_ucas",
    "identify_loss_scenarios",
    "derive_requirements",
    "all",
]

# The installed package directory. Template paths are relative to it, so a
# digest never depends on the working directory or on where the package sits.
PACKAGE_DIR = Path(__file__).resolve().parent.parent

# Fields a judgement action has and a deterministic action lacks.
JUDGEMENT_FIELDS = ("family", "view", "question", "answer")

# The data fields the digest covers. The three functions are code, and the
# answer enters the digest as its JSON Schema.
DIGEST_FIELDS = (
    "name",
    "title",
    "renamed_from",
    "step",
    "family",
    "kind",
    "label",
    "sources",
    "substitutions",
    "procedure",
    "view",
    "concepts",
    "allowed_extensions",
    "not_applicable",
    "question",
    "creates",
    "revises",
    "requires",
    "gates",
    "stop_when",
)


class Citation(Frozen):
    """A published source and where in it: a section, page or slide."""

    source: str
    locator: str


class Subject(Frozen):
    """One item an action enumerates: what a single question is about.

    `key` and `scope` identify the question. `subjects` lists the elements it
    concerns. `scheduled_into` names the action that asks it later, for an item
    this action only marks.
    """

    key: str
    scope: str = ""
    subjects: tuple[str, ...]
    deps: QuestionDeps
    scheduled_into: str | None = None


Enumerator = Callable[[Snapshot], tuple[Subject, ...]]
# The subject an enumerator would give for one key, built without the others.
Locator = Callable[[Snapshot, str], Subject | None]
JudgementConsequence = Callable[[Snapshot, Subject, BaseModel], CandidateDelta]
DeterministicConsequence = Callable[[Snapshot, Subject], CandidateDelta]
# Pairs of (field name, allowed values) that narrow one child's reply schema.
Choices = Callable[[Snapshot, Subject], tuple[tuple[str, tuple[str, ...]], ...]]

ActionName = Annotated[str, Field(pattern=r"^[a-z]+(_[a-z]+){1,3}$", max_length=40)]


class ActionSpec(Frozen):
    """One action of the method, judgement or deterministic.

    A judgement action asks the model through `question`, a template path
    relative to the package, and reads the reply with `answer`. A deterministic
    action runs code. Both enumerate their subjects. `procedure` lists the
    steps the model follows. `label` says how the action relates to its
    `sources`: stated by them, an operational form of them, or ours.
    `choices` optionally narrows a reply field per child. `dedupes` says
    whether a question asked again reuses the records its newest answer made and
    keeps that answer when the reply says the same and adds nothing. An action
    whose later steps count its answers or records, or tell them apart by id and
    revision, sets it to False: each ask must leave answers and records of its own.
    `not_applicable` says whether the question may end not applicable: only an
    action whose question text names a case in which the question does not apply
    to its subject sets it. A reply that gives that kind to any other question is
    invalid, because the procedure of that question always applies.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    name: ActionName
    title: str
    renamed_from: tuple[str, ...]
    step: StepName
    family: str | None
    kind: Literal["judgement", "deterministic"]
    label: Literal["transcription", "operationalisation", "ours"]
    sources: tuple[Citation, ...]
    substitutions: tuple[str, ...]
    procedure: tuple[str, ...] = Field(min_length=1)
    enumerate: Enumerator
    view: str | None
    concepts: tuple[str, ...]
    allowed_extensions: tuple[str, ...]
    not_applicable: bool = False
    question: str | None
    answer: AnswerSchema | None
    consequence: JudgementConsequence | DeterministicConsequence
    creates: tuple[str, ...]
    revises: tuple[str, ...]
    requires: tuple[str, ...]
    gates: tuple[str, ...]
    stop_when: str
    choices: Choices | None = None
    dedupes: bool = True
    locate: Locator | None = None

    @model_validator(mode="after")
    def _is_well_formed(self) -> Self:
        problem = kind_problem(self) or sources_problem(self)
        if problem:
            raise ValueError(f"{self.name}: {problem}")
        return self


def kind_problem(spec: ActionSpec) -> str | None:
    """What is wrong with the judgement-only fields of `spec`, or None."""
    if spec.kind == "judgement":
        return judgement_problem(spec)
    return deterministic_problem(spec)


def judgement_problem(spec: ActionSpec) -> str | None:
    absent = [f for f in JUDGEMENT_FIELDS if getattr(spec, f) is None]
    return f"a judgement action needs {', '.join(absent)}" if absent else None


def deterministic_problem(spec: ActionSpec) -> str | None:
    present = [f for f in JUDGEMENT_FIELDS if getattr(spec, f) is not None]
    return f"a deterministic action has no {', '.join(present)}" if present else None


def sources_problem(spec: ActionSpec) -> str | None:
    """A cited label needs a source; only `ours` may go without."""
    if spec.label != "ours" and not spec.sources:
        return f"label {spec.label} needs at least one source"
    return None


def sha256_json(value: Any) -> str:
    """The sha256 of the canonical JSON of `value`: sorted keys, no spaces."""
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def template_file(question: str) -> Path | None:
    """The template file inside the package, or None when there is none.

    A path that leaves the package directory counts as no file.
    """
    root = PACKAGE_DIR.resolve()
    path = (root / question).resolve()
    return path if path.is_relative_to(root) and path.is_file() else None


def template_part(question: str | None) -> dict[str, str] | None:
    """The template's contribution to a digest: its bytes, else its path."""
    if question is None:
        return None
    path = template_file(question)
    if path is None:
        return {"path": question}
    return {"bytes": hashlib.sha256(path.read_bytes()).hexdigest()}


def spec_digest(spec: ActionSpec) -> str:
    """The sha256 that changes when the spec's data or its template changes.

    The digest covers the data fields, the answer schema and the template
    file's bytes. It falls back to the template path while the file is absent.
    """
    return sha256_json(
        {
            "data": spec.model_dump(mode="json", include=set(DIGEST_FIELDS)),
            "answer": None if spec.answer is None else spec.answer.json_schema(),
            "template": template_part(spec.question),
        }
    )
