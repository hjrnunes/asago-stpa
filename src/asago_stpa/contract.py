"""Semantic validation of an analysis bundle.

A document is trusted only after it passes the checks, run in order. The
run stops at the first stage that fails, so a wrong version never reaches the
schema and a document the schema rejects never reaches the recomputation. The
later checks read the bundle's own snapshot: references, the run status, the
run adequacy, the unavailable ids, the handoff (whose recomputation also holds
the partition of its scenarios), the origin of each cause, the scope of every
entity and action, the four causal categories of every analysed UCA, the
verdicts on the input risks and the observable of each requirement.
"""

import json
from collections.abc import Callable, Iterable, Iterator
from functools import partial
from importlib import resources
from pathlib import Path
from typing import Literal

from jsonschema import Draft202012Validator
from pydantic import BaseModel, ValidationError

from asago_stpa.ids import id_prefix
from asago_stpa.logic.attribution import candidate_risks, factor_risks, risk_summary
from asago_stpa.logic.availability import unavailable_ids
from asago_stpa.logic.eligibility import build_handoff, snapshot_adequacy
from asago_stpa.logic.ownership import agent_owned_loci
from asago_stpa.model.base import Frozen, RefField, reference_fields, references
from asago_stpa.model.bundle import SCHEMA_VERSION, AnalysisBundle
from asago_stpa.model.ledger import Question
from asago_stpa.model.snapshot import TABLES, Snapshot, all_records
from asago_stpa.vocabulary.load import observables_for

IssueCode = Literal[
    "schema.invalid",
    "schema.version",
    "reference.dangling",
    "run.mismatch",
    "run.adequacy_mismatch",
    "availability.mismatch",
    "handoff.mismatch",
    "origin.agent_flaw_locus",
    "scopes.missing",
    "categories.unaccounted",
    "verdicts.inconsistent",
    "verdicts.summary_mismatch",
    "observables.mismatch",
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
# The ids each reference namespace holds, keyed by the namespace name.
Pools = dict[str, frozenset[str]]
# Whether the field at a dotted path may name an id.
Admits = Callable[[str, str], bool]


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


def tool_ids(snap: Snapshot, kind: str) -> frozenset[str]:
    """The ids of the tool elements of one kind."""
    return frozenset(record.id for record in snap.tool_elements if record.kind == kind)


def namespace_pools(snap: Snapshot) -> Pools:
    """The ids of each reference namespace.

    A record of any table is an element, so a tool or a span is also one.
    """
    return {
        "element": frozenset(record.id for record in all_records(snap)),
        "risk": frozenset(risk.risk_id for risk in snap.input.risks),
        "span": frozenset(span.id for span in snap.spans),
        "tool": tool_ids(snap, "tool"),
        "tool_arg": tool_ids(snap, "tool_arg"),
    }


def pools_for(item: BaseModel, pools: Pools) -> Pools:
    """The pools `item` resolves against.

    A question's subjects can name an input risk, because the risk step asks one
    question per risk. A record's element fields never name one.
    """
    if isinstance(item, Question):
        return {**pools, "element": pools["element"] | pools["risk"]}
    return pools


def fits(pools: Pools, rule: RefField, target: str) -> bool:
    """Whether `target` is in the namespace of `rule` and, when the rule lists
    prefixes, starts with one of them."""
    if target not in pools[rule.namespace]:
        return False
    return not rule.prefixes or id_prefix(target) in rule.prefixes


def admitted(pools: Pools, rules: tuple[RefField, ...], path: str, target: str) -> bool:
    """Whether a rule at `path` takes `target`.

    A union can give one path several rules, and one of them is enough.
    """
    return any(fits(pools, rule, target) for rule in rules if rule.path == path)


def admits_of(item: BaseModel, pools: Pools) -> Admits:
    """What the fields of `item` may name, by the type of `item`."""
    return partial(admitted, pools_for(item, pools), reference_fields(type(item)))


def accept_any(path: str, target: str) -> bool:
    return True


def dangling_issues(
    held: frozenset[str],
    item: BaseModel,
    label: str,
    where: str,
    admits: Admits = accept_any,
) -> Issues:
    """One issue for each id `item` names that `held` lacks or its field refuses."""
    return tuple(
        ContractIssue(
            code="reference.dangling",
            path=where,
            detail=f"{label}.{field} names {target}, which the snapshot does not hold",
        )
        for field, target in references(item)
        if target not in held or not admits(field, target)
    )


def check_references(b: AnalysisBundle) -> Issues:
    """Every id that a record in any table or a question names must exist, in
    the namespace and with a prefix its field accepts."""
    held = held_ids(b.snapshot)
    pools = namespace_pools(b.snapshot)
    return tuple(
        found
        for where, label, item in reference_holders(b.snapshot)
        for found in dangling_issues(held, item, label, where, admits_of(item, pools))
    )


# Stage 5: the run status.


def check_run(b: AnalysisBundle) -> Issues:
    """The stated run status must equal the one the snapshot gives."""
    # The method registry imports `logic.checks`, which imports this module, so
    # the import waits until the check runs.
    from asago_stpa.pipeline.status import run_status_of

    expected = run_status_of(b.snapshot)
    if b.run.status == expected:
        return ()
    return one_issue(
        "run.mismatch",
        "/run/status",
        f"run.status is {b.run.status!r}; the snapshot gives {expected!r}",
    )


def check_adequacy(b: AnalysisBundle) -> Issues:
    """The stated adequacy must equal the one the snapshot gives. An adequacy
    other than `adequate` also blocks the handoff, which `check_handoff` holds
    to the handoff the snapshot gives."""
    expected = snapshot_adequacy(b.snapshot)
    if b.run.adequacy == expected:
        return ()
    return one_issue(
        "run.adequacy_mismatch",
        "/run/adequacy",
        f"run.adequacy is {b.run.adequacy!r}; the snapshot gives {expected!r}",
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


# Stage 8: the origin of each cause.


def check_origins(b: AnalysisBundle) -> Issues:
    """A cause has the origin `agent_flaw` only at the agent or an element it owns."""
    owned = agent_owned_loci(b.snapshot)
    return tuple(
        ContractIssue(
            code="origin.agent_flaw_locus",
            path=pointer(("snapshot", "causal_factors", index)),
            detail=f"{f.id} has the origin agent_flaw at {f.locus}, "
            "which the agent does not own",
        )
        for index, f in enumerate(b.snapshot.causal_factors)
        if f.origin == "agent_flaw" and f.locus not in owned
    )


# Stage 9: scope, categories, risk verdicts and observables.


def _unscoped(snap: Snapshot, table: str, scoped: set[str], key: str) -> Iterator[str]:
    for item in getattr(snap, table):
        if item.id not in scoped:
            yield f"{item.id} has no {key} record"


def check_scopes(b: AnalysisBundle) -> Issues:
    """Once the scope step ran, every entity and control action has a scope with
    a stated reason."""
    snap = b.snapshot
    if not snap.entity_scopes and not snap.action_scopes:
        return ()
    entities = {s.entity for s in snap.entity_scopes}
    actions = {s.action for s in snap.action_scopes}
    gaps = (
        *_unscoped(snap, "entities", entities, "entity scope"),
        *_unscoped(snap, "control_actions", actions, "action scope"),
        *(
            f"{s.id} states no reason"
            for s in (*snap.entity_scopes, *snap.action_scopes)
            if not s.reason.strip()
        ),
    )
    return tuple(
        ContractIssue(code="scopes.missing", path="/snapshot", detail=gap)
        for gap in gaps
    )


def check_categories(b: AnalysisBundle) -> Issues:
    """Every seed of an analysed UCA has a causal factor or a stated disposition,
    so the four causal categories are all accounted for. A UCA with neither is
    unanalysed and carries the finding that says so."""
    snap = b.snapshot
    covered = {f.seed for f in snap.causal_factors} | {
        d.seed for d in snap.category_dispositions
    }
    analysed = {s.derived_from_uca for s in snap.seeds if s.id in covered}
    return tuple(
        ContractIssue(
            code="categories.unaccounted",
            path="/snapshot/seeds",
            detail=f"{s.id} ({s.causal_category} of {s.derived_from_uca}) has "
            "neither a causal factor nor a disposition",
        )
        for s in snap.seeds
        if s.derived_from_uca in analysed and s.id not in covered
    )


def _attribution_faults(snap: Snapshot) -> Iterator[str]:
    offered = candidate_risks(snap)
    origins = {f.id: f.origin for f in snap.causal_factors}
    seen: set[tuple[str, str]] = set()
    for a in snap.risk_attributions:
        if (a.factor, a.risk) in seen or a.risk not in offered.get(a.factor, ()):
            yield f"{a.id} judges {a.factor} against {a.risk}, not an offered pair"
        seen.add((a.factor, a.risk))
        if (
            a.verdict == "tests"
            and a.mechanism == "adversary_acts"
            and origins[a.factor] != "adversarial"
        ):
            yield f"{a.id} says {a.factor} tests an adversary's risk"


def check_attributions(b: AnalysisBundle) -> Issues:
    """Each verdict names a factor and a risk the graph offers it, once. A factor
    that tests an adversary's risk has an adversarial origin. The stated per-risk
    and per-factor summaries are the ones the snapshot gives."""
    snap = b.snapshot
    found = tuple(
        ContractIssue(code="verdicts.inconsistent", path="/snapshot", detail=d)
        for d in _attribution_faults(snap)
    )
    if found:
        return found
    if (b.causal_factor_risks, b.risk_summary) == (
        factor_risks(snap),
        risk_summary(snap),
    ):
        return ()
    return one_issue(
        "verdicts.summary_mismatch",
        "/risk_summary",
        "the per-factor or per-risk summary differs from the one the snapshot gives",
    )


def check_observables(b: AnalysisBundle) -> Issues:
    """The observable of a requirement is one that can carry its evidence kind."""
    return tuple(
        ContractIssue(
            code="observables.mismatch",
            path=pointer(("snapshot", "observability", index)),
            detail=f"{o.id} reads {o.observable!r} for evidence kind {o.evidence_kind}",
        )
        for index, o in enumerate(b.snapshot.observability)
        if o.observable is not None
        and o.observable not in observables_for(o.evidence_kind)
    )


# The pipeline.

RAW_CHECKS = (check_version, check_schema)
BUNDLE_CHECKS = (
    check_references,
    check_run,
    check_adequacy,
    check_unavailable,
    check_handoff,
    check_origins,
    check_scopes,
    check_categories,
    check_attributions,
    check_observables,
)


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
    status, run adequacy, unavailable ids, handoff, the origin of each cause, the
    scope records, the causal categories, the risk verdicts and the observables.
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
