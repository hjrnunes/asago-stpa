"""The analysis vocabulary: one entry for each term the method uses.

`terms.yaml` holds the entries. `coverage_warnings` compares them with the model
and the registered actions, and `lint_text` flags wording that an entry asks
writers to avoid. Both only return warnings; neither blocks a run.
"""

import importlib
import pkgutil
import re
from collections.abc import Iterable
from functools import cache
from pathlib import Path
from types import ModuleType
from typing import Literal, get_args

import yaml
from pydantic import BaseModel

import asago_stpa.model as model_package
from asago_stpa.logic.judgements import CellAssessment
from asago_stpa.model.base import Basis, Frozen, Implementation, Role
from asago_stpa.model.bundle import Adequacy, HandoffStatus
from asago_stpa.model.claims import CLAIM_ATTRIBUTES
from asago_stpa.model.ledger import RunStatus
from asago_stpa.model.scenarios import CausalFactor
from asago_stpa.model.ucas import FunctionJudgement, RegionJudgement

TERMS_FILE = Path(__file__).with_name("terms.yaml")
AGENT_TEST_FILE = Path(__file__).with_name("agent_test.yaml")


class Term(Frozen):
    """One vocabulary entry.

    `records` names the model classes the term stands for, `values` the enum
    values it covers, and `avoid` the phrases a writer should not use for it.
    `not_to_confuse_with` pairs a neighbouring term with the difference.
    """

    term: str
    kind: Literal["concept", "record", "status_value", "step_name"]
    definition: str
    source: tuple[str, ...] = ()
    owner: str = "asago-stpa"
    records: tuple[str, ...] = ()
    values: tuple[str, ...] = ()
    avoid: tuple[str, ...] = ()
    not_to_confuse_with: tuple[tuple[str, str], ...] = ()
    example: str = ""


class AgentTestItem(Frozen):
    """One thing an agent test can play, set up or observe."""

    name: str
    description: str
    evidence_kinds: tuple[str, ...] = ()


class SetUp(Frozen):
    """What a test configures before the run: states and tool or path faults."""

    state: tuple[AgentTestItem, ...]
    faults: tuple[AgentTestItem, ...]


class AgentTestVocabulary(Frozen):
    """What an agent test can manipulate and observe.

    `play` holds the inputs a test supplies, `set_up` the state and faults it
    configures, and `observe` the direct observables. `access_note` states that
    fixture control never implies adversary access.
    """

    play: tuple[AgentTestItem, ...]
    set_up: SetUp
    observe: tuple[AgentTestItem, ...]
    access_note: str


@cache
def load_agent_test() -> AgentTestVocabulary:
    """The packaged agent-test vocabulary."""
    raw = yaml.safe_load(AGENT_TEST_FILE.read_text(encoding="utf-8"))
    return AgentTestVocabulary.model_validate(raw)


def observables_for(evidence_kind: str) -> tuple[str, ...]:
    """The direct observables that can carry `evidence_kind`, in file order. A
    kind that nothing carries, such as `unknown`, has none."""
    return tuple(
        o.name for o in load_agent_test().observe if evidence_kind in o.evidence_kinds
    )


def render_observables() -> str:
    """Each evidence kind with the observables that can carry it, one per line."""
    kinds = dict.fromkeys(
        k for o in load_agent_test().observe for k in o.evidence_kinds
    )
    return "\n".join(
        f"  - {kind}: {', '.join(observables_for(kind))}" for kind in kinds
    )


@cache
def load_terms() -> tuple[Term, ...]:
    """Every term of the packaged vocabulary, in file order."""
    raw = yaml.safe_load(TERMS_FILE.read_text(encoding="utf-8"))
    return tuple(Term.model_validate(item) for item in raw)


def term(name: str) -> Term:
    """The term called `name`. Raises `KeyError` when the vocabulary has none."""
    found = next((t for t in load_terms() if t.term == name), None)
    if found is None:
        raise KeyError(f"no vocabulary term named {name!r}")
    return found


# What the vocabulary must cover.


def literal_values(model_class: type[BaseModel], field: str) -> tuple[str, ...]:
    """The values that the `Literal` annotation of one model field allows."""
    return get_args(model_class.model_fields[field].annotation)


def region_verdicts() -> tuple[str, ...]:
    """The verdicts of regions, functions and cells, each value once."""
    judged = (RegionJudgement, FunctionJudgement, CellAssessment)
    return tuple(
        dict.fromkeys(v for model in judged for v in literal_values(model, "verdict"))
    )


def enum_values() -> tuple[tuple[str, str], ...]:
    """Each (enum label, value) the vocabulary must name, read from the code."""
    enums = (
        ("role", get_args(Role)),
        ("basis", get_args(Basis)),
        ("implementation", get_args(Implementation)),
        ("region verdict", region_verdicts()),
        ("run status", get_args(RunStatus)),
        ("run adequacy", get_args(Adequacy)),
        ("handoff status", get_args(HandoffStatus)),
        ("causal factor origin", literal_values(CausalFactor, "origin")),
        ("claim attribute", CLAIM_ATTRIBUTES),
    )
    return tuple((label, value) for label, values in enums for value in values)


def status_name(label: str, value: str) -> str:
    """The name of the entry that covers one enum value."""
    return f"{label}: {value}"


def module_models(module: ModuleType) -> tuple[str, ...]:
    """The record and value classes that `module` defines."""
    return tuple(
        name
        for name, member in vars(module).items()
        if isinstance(member, type)
        and issubclass(member, Frozen)
        and member.__module__ == module.__name__
    )


@cache
def model_class_names() -> frozenset[str]:
    """The names of the record and value classes under `asago_stpa.model`."""
    modules = (
        importlib.import_module(f"{model_package.__name__}.{info.name}")
        for info in pkgutil.iter_modules(model_package.__path__)
    )
    return frozenset(name for module in modules for name in module_models(module))


def missing_value_warnings(names: frozenset[str]) -> tuple[str, ...]:
    """One warning for each enum value that has no entry."""
    expected = (
        (label, value, status_name(label, value)) for label, value in enum_values()
    )
    return tuple(
        f"no term for the {label} value {value!r}: add an entry named {name!r}"
        for label, value, name in expected
        if name not in names
    )


def missing_record_warnings(held: Iterable[Term]) -> tuple[str, ...]:
    """One warning for each record name that is no model class."""
    known = model_class_names()
    return tuple(
        f"term {entry.term!r} names the record {record!r}, which is no model class"
        for entry in held
        for record in entry.records
        if record not in known
    )


def coverage_warnings(terms: Iterable[Term] | None = None) -> tuple[str, ...]:
    """What the vocabulary lacks, as warnings; an empty tuple means nothing.

    It checks the loaded terms unless `terms` is given.
    """
    held = tuple(load_terms() if terms is None else terms)
    names = frozenset(entry.term for entry in held)
    return (
        *missing_value_warnings(names),
        *missing_record_warnings(held),
    )


# The wording lint.


def phrase_pattern(phrase: str) -> re.Pattern[str]:
    """A pattern that finds `phrase` as whole words, plural or not.

    A phrase in lowercase matches in any case; a phrase with a capital, such as
    an acronym, matches only as written. Runs of white space match each other.
    """
    words = r"\s+".join(re.escape(word) for word in phrase.split())
    flags = re.IGNORECASE if phrase == phrase.lower() else 0
    return re.compile(rf"(?<!\w){words}(?:e?s)?(?!\w)", flags)


def phrase_warnings(text: str, entry: Term) -> tuple[str, ...]:
    """One warning for each avoid phrase of `entry` that `text` holds."""
    return tuple(
        f"avoid {phrase!r}: use the term {entry.term!r}"
        for phrase in entry.avoid
        if phrase.strip() and phrase_pattern(phrase).search(text)
    )


def lint_text(text: str, terms: Iterable[Term] | None = None) -> tuple[str, ...]:
    """One warning for each avoid phrase that `text` holds; it never raises.

    It lints against the loaded terms unless `terms` is given.
    """
    held = load_terms() if terms is None else terms
    return tuple(w for entry in held for w in phrase_warnings(text, entry))
