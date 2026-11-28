"""Tests that a finding a model answer raised is reported again once it goes stale.

Each scenario answers the questions of one judgement action through the engine
(`compile_submission` and `apply`), which leaves open findings. A change that names
something a finding read makes it stale and makes its question stale too. The
answer to that question, the same one again, reports the cause that remains as one
fresh open finding. A finding no change touched stays open, and an answer that
repeats a cause an open finding holds adds no second one.
"""

import json
from collections import Counter
from collections.abc import Callable
from typing import NamedTuple

import pytest
from core_helpers import Case, child_of, delta_of, flat_of, prepare
from ledger import ledger_helpers as h
from logic.logic_helpers import effect_claim

from asago_stpa.aliasing import ViewRefs, build_alias_table
from asago_stpa.core import apply
from asago_stpa.delta import CandidateDelta, Edit
from asago_stpa.model.base import QuestionDeps
from asago_stpa.model.findings import Finding
from asago_stpa.model.ledger import QuestionKey
from asago_stpa.model.snapshot import Snapshot, get, with_added

UNRELATED = "inputs.risk_incomplete"
WAITING = ("open", "stale")

UNENFORCED = "structure.constraint_unenforced"
UNDOCUMENTED = "structure.enforcement_undocumented"
INCONSISTENT = "coordination.models_inconsistent"
NOTE = "structure.review_note"
UNCITED = "uca.vulnerability_uncited"
WORDING = "purpose.wording_review"

# What a finding is, apart from its id: the rule and the elements it names.
Kind = tuple[str, tuple[str, ...]]


class Scenario(NamedTuple):
    """One judgement rule under one change.

    `fixture` holds the snapshot before the answers and `reply` is the answer to
    each question of `action`. `change` makes the delta that names what some
    findings read. `found` lists the findings the first answers leave open, `staled`
    those that the change makes stale and `questions` the subjects of the questions
    it makes stale.
    """

    rule: str
    fixture: str
    action: str
    reply: Callable[[QuestionKey], dict]
    refs: ViewRefs
    change: Callable[[Snapshot], CandidateDelta]
    found: tuple[Kind, ...]
    staled: tuple[Kind, ...]
    questions: frozenset[str]


# Builders.


def _editing(snap: Snapshot, item_id: str, **fields) -> CandidateDelta:
    """The delta that sets `fields` of a record at the revision it holds."""
    edit = Edit(
        id=item_id,
        rev=get(snap, item_id).rev,
        fields=tuple((name, json.dumps(value)) for name, value in fields.items()),
    )
    return CandidateDelta(base_rev=snap.rev, edits=(edit,))


def _claiming(
    snap: Snapshot, claim_id: str, result: str, flow: str = "CF-1"
) -> CandidateDelta:
    """The delta that adds one effect claim of `flow`."""
    claim = effect_claim(claim_id, result, flow)
    return CandidateDelta(base_rev=snap.rev, claims=(claim,))


def _with_unrelated(snap: Snapshot) -> Snapshot:
    """`snap` with an open finding that reads a table no delta here touches."""
    other = Finding(
        id="FND-9",
        rule=UNRELATED,
        kind="coverage_gap",
        severity="warning",
        subjects=(),
        dependencies=QuestionDeps(collections=(("risk_dispositions", "x"),)),
        status="open",
        message="A risk is incomplete.",
    )
    return with_added(snap, other)


def _waiting(snap: Snapshot, action: str) -> tuple[QuestionKey, ...]:
    """The questions of `action` that wait for an answer."""
    return tuple(
        q.key for q in snap.questions if q.key.action == action and q.status in WAITING
    )


def _case(snap: Snapshot, scenario: Scenario, request_id: str) -> Case:
    """One request that asks every question of the action that waits."""
    children = tuple(
        child_of(snap, scenario.action, key.subject, key.scope, f"c{number}")
        for number, key in enumerate(_waiting(snap, scenario.action), 1)
    )
    aliases = build_alias_table(snap, scenario.refs)
    return Case(snap, prepare(snap, children, request_id=request_id, aliases=aliases))


def _answered(snap: Snapshot, scenario: Scenario, request_id: str) -> Snapshot:
    """`snap` after the engine compiled and applied the replies to the one request
    that asks the questions of the action that wait."""
    case = _case(snap, scenario, request_id)
    replies = {c.child: scenario.reply(c.key) for c in case.prepared.child_info}
    return apply(snap, delta_of(case, replies))


def _first(request: pytest.FixtureRequest, scenario: Scenario) -> Snapshot:
    """The snapshot after the first request, with a finding that no change here
    touches."""
    opened = h.open_rows(request.getfixturevalue(scenario.fixture), scenario.action)
    return _with_unrelated(_answered(opened, scenario, "req-1"))


def _stale_questions(snap: Snapshot, action: str) -> Snapshot:
    """`snap` with every question of `action` stale, as the ledger leaves them when
    their dependencies move without a change naming them."""
    held = tuple(
        h.with_status(q, "stale") if q.key.action == action else q
        for q in snap.questions
    )
    return snap.model_copy(update={"questions": held})


def _standing(snap: Snapshot) -> Counter[tuple[str, tuple[str, ...], str]]:
    """How many findings of each rule and subjects hold each status."""
    return Counter((f.rule, f.subjects, f.status) for f in snap.findings)


def _expected(
    scenario: Scenario, stage: str
) -> Counter[tuple[str, tuple[str, ...], str]]:
    """The findings the scenario leaves after `stage`: `first`, `changed` (the
    staled ones go stale) or `again` (and each is open once more)."""
    held = Counter({(UNRELATED, (), "open"): 1})
    held.update((rule, subjects, "open") for rule, subjects in scenario.found)
    if stage == "first":
        return held
    for rule, subjects in scenario.staled:
        held[(rule, subjects, "open")] -= 1
        held[(rule, subjects, "stale")] += 1
        if stage == "again":
            held[(rule, subjects, "open")] += 1
    return +held


# The replies.


def _enforcement(key: QuestionKey) -> dict:
    """`SC-1a` is unenforced and a sentence shows it, `SC-1b` is unenforced and no
    sentence does; the others cannot be assessed."""
    status = "no_action" if key.subject in ("SC-1a", "SC-1b") else "not_assessable"
    spans = ["S1"] if key.subject == "SC-1a" else []
    return flat_of(
        key, kind="answer", status=status, actions=[], reason="none", spans=spans
    )


def _coordination(key: QuestionKey) -> dict:
    return flat_of(
        key, kind="answer", answer="inconsistent", reason="they clash", spans=[]
    )


def _review(key: QuestionKey) -> dict:
    rename = {"element": "CA-1", "field": "label", "value": "pay_it"}
    tips = [
        {"tip": "no_vague_labels", "ok": False, "edits": [rename], "note": "Vague."},
        {"tip": "every_process_controlled", "ok": False, "edits": [], "note": "None."},
    ]
    return flat_of(key, kind="answer", tips=tips)


def _review_note(key: QuestionKey) -> dict:
    tips = [
        {"tip": "every_process_controlled", "ok": False, "edits": [], "note": "None."}
    ]
    return flat_of(key, kind="answer", tips=tips)


def _gap(key: QuestionKey) -> dict:
    return flat_of(key, kind="answer", disposition="gap", ucas=[], reason="Unsaid.")


def _adequate(key: QuestionKey) -> dict:
    return flat_of(key, kind="answer", adequate=True, issues=[])


# The scenarios.

SPANS = ViewRefs(spans={"SP-1"})
ENFORCED = (("structure.constraint_unenforced", ("SC-1a",)),)
BOTH = (*ENFORCED, ("structure.enforcement_undocumented", ("SC-1b",)))
ACTING = (
    (INCONSISTENT, ("CA-1", "F-1", "V-1")),
    (INCONSISTENT, ("CA-2", "F-1", "V-5")),
    (INCONSISTENT, ("R-1",)),
    (INCONSISTENT, ("X-2",)),
    (INCONSISTENT, ("E-2",)),
)


def _scenario(name: str, rule: str, **fields) -> tuple[str, Scenario]:
    return name, Scenario(rule=rule, **fields)


SCENARIOS = dict(
    (
        _scenario(
            "unenforced-constraint-edited",
            UNENFORCED,
            fixture="pay_snapshot_controllers",
            action="assess_constraint_enforcement",
            reply=_enforcement,
            refs=SPANS,
            change=lambda s: _editing(s, "SC-1a", statement="Pay approved bills."),
            found=BOTH,
            staled=ENFORCED,
            questions=frozenset({"SC-1a"}),
        ),
        _scenario(
            "unenforced-action-edited",
            UNENFORCED,
            fixture="pay_snapshot_controllers",
            action="assess_constraint_enforcement",
            reply=_enforcement,
            refs=SPANS,
            change=lambda s: _editing(s, "CA-1", label="pay_it"),
            found=BOTH,
            staled=BOTH,
            questions=frozenset({"SC-1a", "SC-1b", "SC-5a", "SC-5b"}),
        ),
        _scenario(
            "undocumented-constraint-edited",
            UNDOCUMENTED,
            fixture="pay_snapshot_controllers",
            action="assess_constraint_enforcement",
            reply=_enforcement,
            refs=SPANS,
            change=lambda s: _editing(s, "SC-1b", statement="Pay approved bills."),
            found=BOTH,
            staled=(BOTH[1],),
            questions=frozenset({"SC-1b"}),
        ),
        _scenario(
            "undocumented-action-edited",
            UNDOCUMENTED,
            fixture="pay_snapshot_controllers",
            action="assess_constraint_enforcement",
            reply=_enforcement,
            refs=SPANS,
            change=lambda s: _editing(s, "CA-1", label="pay_it"),
            found=BOTH,
            staled=BOTH,
            questions=frozenset({"SC-1a", "SC-1b", "SC-5a", "SC-5b"}),
        ),
        _scenario(
            "note-record-edited",
            NOTE,
            fixture="pay_snapshot_controllers",
            action="review_control_structure",
            reply=_review_note,
            refs=ViewRefs(elements={"CA-1"}),
            change=lambda s: _editing(s, "E-4", name="the mail service"),
            found=((NOTE, ()),),
            staled=((NOTE, ()),),
            questions=frozenset({"control_structure"}),
        ),
        _scenario(
            "inconsistent-responsibility-edited",
            INCONSISTENT,
            fixture="pay_snapshot_two_holders",
            action="assess_coordination",
            reply=_coordination,
            refs=ViewRefs(),
            change=lambda s: _editing(s, "R-1", statement="Approve each bill."),
            found=((INCONSISTENT, ("R-1",)),),
            staled=((INCONSISTENT, ("R-1",)),),
            questions=frozenset({"R-1"}),
        ),
        _scenario(
            "inconsistent-effect-claim-added",
            INCONSISTENT,
            fixture="pay_snapshot_acting",
            action="assess_coordination",
            reply=_coordination,
            refs=ViewRefs(),
            change=lambda s: _claiming(s, "n1", "refund"),
            found=ACTING,
            staled=(ACTING[0],),
            questions=frozenset({"CA-1+F-1+V-1"}),
        ),
        _scenario(
            "inconsistent-effect-claim-of-another-action-added",
            INCONSISTENT,
            fixture="pay_snapshot_acting",
            action="assess_coordination",
            reply=_coordination,
            refs=ViewRefs(),
            change=lambda s: _claiming(s, "n1", "refund", "CF-2"),
            found=ACTING,
            staled=(ACTING[1],),
            questions=frozenset({"CA-2+F-1+V-5"}),
        ),
        _scenario(
            "uncited-vulnerability-edited",
            UNCITED,
            fixture="pay_snapshot_uncited",
            action="explain_uncited_vulnerabilities",
            reply=_gap,
            refs=ViewRefs(),
            change=lambda s: _editing(s, "V-5", about=["X-1"]),
            found=((UNCITED, ("V-5",)),),
            staled=((UNCITED, ("V-5",)),),
            questions=frozenset({"V-5"}),
        ),
        _scenario(
            "wording-vulnerability-edited",
            WORDING,
            fixture="pay_snapshot_vulns",
            action="review_vulnerability_wording",
            reply=_adequate,
            refs=ViewRefs(),
            change=lambda s: _editing(s, "V-1", condition="The assistant pays a bill."),
            found=((WORDING, ("V-1", "V-5")),),
            staled=((WORDING, ("V-1", "V-5")),),
            questions=frozenset({"V-1"}),
        ),
    )
)
EACH = pytest.mark.parametrize("scenario", SCENARIOS.values(), ids=SCENARIOS.keys())


# A finding goes stale with what it read and is reported again.


@EACH
def test_the_answers_leave_one_open_finding_for_each_cause(request, scenario):
    first = _first(request, scenario)
    assert _standing(first) == _expected(scenario, "first")
    assert {q.status for q in first.questions} == {"answered"}


@EACH
def test_a_change_to_what_a_finding_read_stales_it_and_its_question(request, scenario):
    first = _first(request, scenario)
    after = apply(first, scenario.change(first))
    assert _standing(after) == _expected(scenario, "changed")
    stale = {q.key.subject for q in after.questions if q.status == "stale"}
    assert stale == scenario.questions
    assert {q.key for q in after.questions if q.status == "stale"} == set(
        _waiting(after, scenario.action)
    )


@EACH
def test_the_answer_again_reports_each_cause_that_remains_once(request, scenario):
    first = _first(request, scenario)
    after = apply(first, scenario.change(first))
    again = _answered(after, scenario, "req-2")
    assert _standing(again) == _expected(scenario, "again")
    assert {q.status for q in again.questions} == {"answered"}
    held = {f.id: f for f in first.findings}
    fresh = [f for f in again.findings if f.id not in held and f.status == "open"]
    assert len(fresh) == len(scenario.staled)
    old = [held[f.id] for f in after.findings if f.status == "stale"]
    assert sorted((f.rule, f.subjects, f.message) for f in fresh) == sorted(
        (f.rule, f.subjects, f.message) for f in old
    )


@EACH
def test_an_answer_that_reports_a_cause_again_is_not_kept(request, scenario):
    """A stale finding holds no finding of the delta, so the answer that reports its
    cause again has an effect and is recorded: reusing the answer before would hide
    the report."""
    first = _first(request, scenario)
    after = apply(first, scenario.change(first))
    again = _answered(after, scenario, "req-2")
    newest = {a.id for a in again.answers} - {a.id for a in first.answers}
    assert newest
    cited = {
        ref.ref
        for f in again.findings
        if f.status == "open" and f.id not in {g.id for g in first.findings}
        for ref in f.derived_from
        if ref.kind == "answer"
    }
    assert cited
    assert cited <= newest


@EACH
def test_the_same_answer_again_while_the_findings_are_open_adds_none(request, scenario):
    first = _first(request, scenario)
    again = _answered(_stale_questions(first, scenario.action), scenario, "req-2")
    assert again.findings == first.findings
    assert {q.status for q in again.questions} == {"answered"}
