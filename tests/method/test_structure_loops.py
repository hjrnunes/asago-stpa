"""The questions of the control structure and of the explanation of uncited
vulnerabilities read what they show, not what a later step makes.

A step does not reopen from what the steps after it make (R-5). The context
variables come from `select_context_variables`, after the structure, and the
unsafe control actions of another controller come from `explain_belief_update`,
after the explanation of uncited vulnerabilities.
"""

import json

import pytest

from asago_stpa.method.common import (
    CONTEXT_ACTION,
    judged_ucas,
    related_ucas,
    structure_variables,
)
from asago_stpa.method.identify_ucas import explanation_subjects
from asago_stpa.method.structure_review import review_subjects
from asago_stpa.method.structure_sources import belief_subjects, path_subjects
from asago_stpa.model.base import ProvenanceRef, QuestionDeps
from asago_stpa.model.ledger import Answer, QuestionKey
from asago_stpa.model.snapshot import Snapshot, get, with_added, with_replaced

SELECT = QuestionKey(action=CONTEXT_ACTION, subject="CA-1")


def deps_of(subjects) -> list[QuestionDeps]:
    return [s.deps for s in subjects]


def answered(snap: Snapshot, number: int = 90) -> tuple[Snapshot, str]:
    """`snap` with one answer to the selection of context variables."""
    answer = Answer(
        id=f"ANS-{number}",
        question=SELECT,
        request_id=f"req-{number}",
        content_digest=f"digest-{number}",
        payload_json=json.dumps({"kind": "answer"}),
        premises=QuestionDeps(),
    )
    return with_added(snap, answer), answer.id


def another_variable(snap: Snapshot, origin: str | None) -> Snapshot:
    """`snap` with the variable `X-9`, made by the answer `origin` when it names one."""
    cited = () if origin is None else (ProvenanceRef(kind="answer", ref=origin, rev=0),)
    return with_added(
        snap,
        get(snap, "X-1").model_copy(
            update={"id": "X-9", "name": "a variable of its own", "derived_from": cited}
        ),
    )


READERS = {
    "identify_beliefs": belief_subjects,
    "trace_control_paths": path_subjects,
    "review_control_structure": review_subjects,
}


@pytest.mark.parametrize("name", READERS)
def test_a_context_variable_leaves_the_structure_questions_as_they_were(
    pay_snapshot_controllers, name
):
    snap, answer = answered(pay_snapshot_controllers)
    before = deps_of(READERS[name](snap))
    grown = another_variable(snap, answer)
    assert deps_of(READERS[name](grown)) == before


@pytest.mark.parametrize("name", ["trace_control_paths", "review_control_structure"])
@pytest.mark.parametrize("origin", [None, "ANS-1"], ids=["input", "other-answer"])
def test_any_other_variable_reopens_the_structure_questions(
    pay_snapshot_controllers, name, origin
):
    snap, _ = answered(pay_snapshot_controllers)
    before = deps_of(READERS[name](snap))
    grown = another_variable(snap, origin)
    assert deps_of(READERS[name](grown)) != before


def test_the_structure_variables_leave_out_only_what_the_context_step_made(
    pay_snapshot_controllers,
):
    snap, answer = answered(pay_snapshot_controllers)
    held = tuple(v.id for v in snap.variables)
    grown = another_variable(snap, answer)
    assert tuple(v.id for v in structure_variables(grown)) == held
    assert "X-9" in {v.id for v in structure_variables(another_variable(snap, None))}


# The explanation of the vulnerabilities no unsafe control action cites.


def stepped(snap: Snapshot) -> Snapshot:
    """`snap` with an unsafe control action that no judgement made."""
    other = get(snap, "UCA-1").model_copy(
        update={"id": "UCA-9", "from_judgements": (), "vulnerabilities": ("V-1",)}
    )
    return with_added(snap, other)


def test_an_unsafe_control_action_a_step_made_leaves_the_explanations(
    pay_snapshot_uncited,
):
    before = deps_of(explanation_subjects(pay_snapshot_uncited))
    assert before
    grown = stepped(pay_snapshot_uncited)
    assert "UCA-9" in {u.id for u in grown.ucas}
    assert "UCA-9" not in {u.id for u in judged_ucas(grown)}
    assert deps_of(explanation_subjects(grown)) == before


def test_a_new_judged_unsafe_control_action_that_reaches_the_vulnerability_reopens_it(
    pay_snapshot_uncited,
):
    snap = linked(pay_snapshot_uncited)
    before = {s.key: s.deps for s in explanation_subjects(snap)}
    more = get(snap, "UCA-1").model_copy(update={"id": "UCA-9", "rev": 0})
    after = {s.key: s.deps for s in explanation_subjects(with_added(snap, more))}
    assert after["V-5"] != before["V-5"]


def test_an_unsafe_control_action_that_cannot_reach_it_leaves_it_answered(
    pay_snapshot_uncited,
):
    snap = linked(pay_snapshot_uncited)
    more = get(snap, "UCA-1").model_copy(
        update={"id": "UCA-9", "rev": 0, "action": "CA-2", "context": ()}
    )
    before = {s.key: s.deps for s in explanation_subjects(snap)}
    grown = with_added(snap, more)
    assert "UCA-9" not in {u.id for u in related_ucas(grown, get(grown, "V-5"))}
    assert {s.key: s.deps for s in explanation_subjects(grown)} == before


def linked(snap: Snapshot) -> Snapshot:
    """`snap` where the responsibility of `CA-1` traces to the constraint of `V-5`,
    so `UCA-1` can reach `V-5`. `CA-2` has an issuer that traces to nothing."""
    resp = get(snap, get(snap, "CA-1").issuers[0])
    traced = resp.model_copy(update={"rev": resp.rev + 1, "traces_to": ("SC-5a",)})
    other = get(snap, "CA-1").model_copy(update={"id": "CA-2", "issuers": ("R-1",)})
    return with_added(with_replaced(snap, traced), other)


def test_the_related_unsafe_control_actions_are_traced_or_name_a_variable(
    pay_snapshot_uncited,
):
    snap = linked(pay_snapshot_uncited)
    vuln = get(snap, "V-5")
    assert [u.id for u in related_ucas(snap, vuln)] == ["UCA-1"]
    unlinked = get(snap, "V-1")
    assert related_ucas(snap, unlinked) == ()
    named = with_replaced(
        snap, vuln.model_copy(update={"rev": vuln.rev + 1, "about": ("X-1",)})
    )
    assert [u.id for u in related_ucas(named, get(named, "V-1"))] == []
    assert [u.id for u in related_ucas(named, get(named, "V-5"))] == ["UCA-1"]
