"""Tests that an answer leaves out a finding the snapshot already holds, and that
one delta never holds a finding twice.

The consequence of a judgement action may report a cause that no single answer
decides, such as the count of vulnerabilities: every wording question of a request
reports it. A finding is held when the snapshot, or an answer that precedes it in
the same request, has an open or an accepted finding of the same rule, subjects
and message. A stale or a resolved finding is not held: its cause is still there,
so the answer reports it again.
"""

import pytest
from core_helpers import case_of, child_of, delta_of, flat_of, use_spec
from ledger import ledger_helpers as h

from asago_stpa.core import apply, run_deterministic
from asago_stpa.delta import CandidateDelta
from asago_stpa.model.base import QuestionDeps
from asago_stpa.model.findings import Finding
from asago_stpa.model.snapshot import Snapshot

WORDING = "review_vulnerability_wording"
COUNT = "purpose.wording_review"
CRITERIA = (
    "names_component",
    "uses_unsafe_wording",
    "describes_cause",
    "is_outside_control",
)
MESSAGE = "the vulnerability count is 2; the Handbook advises 7 to 10"


def _children(snap: Snapshot, vulnerability: str, criteria: tuple[str, ...]):
    return tuple(
        child_of(snap, WORDING, vulnerability, criterion, f"c{number}")
        for number, criterion in enumerate(criteria, 1)
    )


def _compiled(snap: Snapshot, children, request_id: str = "req-1"):
    """The case of one request over `children`, every one answered as adequate,
    and the delta that compiling the replies gives."""
    case = case_of(snap, children, request_id=request_id)
    replies = {
        c.child: flat_of(c.key, kind="answer", adequate=True, issues=[])
        for c in children
    }
    return case, delta_of(case, replies)


def _answered(snap: Snapshot, vulnerability: str, criteria, request_id: str):
    case, delta = _compiled(snap, _children(snap, vulnerability, criteria), request_id)
    return apply(case.snap, delta)


def _held(status: str) -> Snapshot:
    """The snapshot after one answer reported the count, with that finding
    set to `status`."""
    once = _answered(h.bundle(), "V-1", CRITERIA[:1], "req-1")
    (finding,) = once.findings
    assert (finding.rule, finding.message) == (COUNT, MESSAGE)
    return once.model_copy(
        update={"findings": (finding.model_copy(update={"status": status}),)}
    )


def _finding(handle: str, message: str, subject: str = "V-1") -> Finding:
    return Finding(
        id=handle,
        rule=COUNT,
        kind="review",
        severity="info",
        subjects=(subject,),
        dependencies=QuestionDeps(),
        status="open",
        message=message,
    )


def _reporting(*messages: str):
    """A consequence that reports each of `messages` as one finding."""

    def consequence(snap, subject, content):
        return CandidateDelta(
            findings=tuple(
                _finding(f"n{number}", message)
                for number, message in enumerate(messages, 1)
            )
        )

    return consequence


# Children of one request.


def test_the_answers_of_one_request_report_the_count_once():
    snap = h.bundle()
    children = _children(snap, "V-1", CRITERIA) + _children(snap, "V-5", CRITERIA)
    children = tuple(
        c.model_copy(update={"child": f"c{number}"})
        for number, c in enumerate(children, 1)
    )
    case, delta = _compiled(snap, children)
    assert len(delta.answers) == 8
    assert [f.message for f in delta.findings] == [MESSAGE]
    after = apply(case.snap, delta)
    assert [(f.rule, f.status) for f in after.findings] == [(COUNT, "open")]
    assert {q.status for q in after.questions} == {"answered"}
    assert len(after.questions) == 8


def test_three_answers_in_one_request_leave_one_finding():
    snap = h.bundle()
    case, delta = _compiled(snap, _children(snap, "V-1", CRITERIA[:3]))
    after = apply(case.snap, delta)
    assert [(f.id, f.rule, f.subjects) for f in after.findings] == [
        ("FND-1", COUNT, ("V-1", "V-5"))
    ]


def test_the_finding_kept_cites_the_first_answer_that_reported_it():
    snap = h.bundle()
    _, delta = _compiled(snap, _children(snap, "V-1", CRITERIA[:3]))
    (kept,) = delta.findings
    first = delta.answers[0].id
    assert [p.ref for p in kept.derived_from if p.kind == "answer"] == [first]


def test_children_that_report_different_causes_each_keep_their_finding(monkeypatch):
    def consequence(snap, subject, content):
        return CandidateDelta(findings=(_finding("n1", f"cause of {subject.scope}"),))

    use_spec(monkeypatch, WORDING, consequence=consequence)
    snap = h.bundle()
    case, delta = _compiled(snap, _children(snap, "V-1", CRITERIA[:3]))
    assert [f.message for f in delta.findings] == [
        f"cause of {criterion}" for criterion in CRITERIA[:3]
    ]
    after = apply(case.snap, delta)
    assert [f.status for f in after.findings] == ["open"] * 3


def test_children_that_report_one_cause_among_others_keep_the_order(monkeypatch):
    def consequence(snap, subject, content):
        messages = {
            "names_component": ("a", "b"),
            "uses_unsafe_wording": ("b", "c"),
            "describes_cause": ("a", "d"),
        }[subject.scope]
        return CandidateDelta(
            findings=tuple(
                _finding(f"n{number}", message)
                for number, message in enumerate(messages, 1)
            )
        )

    use_spec(monkeypatch, WORDING, consequence=consequence)
    snap = h.bundle()
    _, delta = _compiled(snap, _children(snap, "V-1", CRITERIA[:3]))
    assert [f.message for f in delta.findings] == ["a", "b", "c", "d"]


# One answer.


def test_an_answer_reports_a_cause_it_names_twice_once(monkeypatch):
    use_spec(monkeypatch, WORDING, consequence=_reporting("a", "b", "a", "c", "b"))
    snap = h.bundle()
    case, delta = _compiled(snap, _children(snap, "V-1", CRITERIA[:1]))
    assert [f.message for f in delta.findings] == ["a", "b", "c"]
    after = apply(case.snap, delta)
    assert [f.message for f in after.findings] == ["a", "b", "c"]


def test_an_answer_reports_the_same_message_about_other_subjects_separately(
    monkeypatch,
):
    def consequence(snap, subject, content):
        return CandidateDelta(
            findings=(_finding("n1", "m", "V-1"), _finding("n2", "m", "V-5"))
        )

    use_spec(monkeypatch, WORDING, consequence=consequence)
    snap = h.bundle()
    _, delta = _compiled(snap, _children(snap, "V-1", CRITERIA[:1]))
    assert [f.subjects for f in delta.findings] == [("V-1",), ("V-5",)]


# Findings the snapshot holds.


@pytest.mark.parametrize("status", ["open", "accepted"])
def test_an_answer_does_not_report_a_finding_that_is_open_or_accepted(status):
    snap = _held(status)
    case, delta = _compiled(snap, _children(snap, "V-5", CRITERIA[:1]), "req-2")
    assert delta.findings == ()
    after = apply(case.snap, delta)
    assert [(f.id, f.status) for f in after.findings] == [("FND-1", status)]
    assert {q.status for q in after.questions} == {"answered"}


@pytest.mark.parametrize("status", ["stale", "resolved"])
def test_an_answer_reports_a_finding_that_is_stale_or_resolved_again(status):
    snap = _held(status)
    case, delta = _compiled(snap, _children(snap, "V-5", CRITERIA[:1]), "req-2")
    after = apply(case.snap, delta)
    assert [(f.id, f.status) for f in after.findings] == [
        ("FND-1", status),
        ("FND-2", "open"),
    ]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("rule", "structure.review_note"),
        ("subjects", ("V-1",)),
        ("message", "the vulnerability count is 3; the Handbook advises 7 to 10"),
    ],
)
def test_an_answer_reports_a_finding_that_differs_in_rule_subjects_or_message(
    field, value
):
    held = _held("open")
    (finding,) = held.findings
    snap = held.model_copy(
        update={"findings": (finding.model_copy(update={field: value}),)}
    )
    _, delta = _compiled(snap, _children(snap, "V-5", CRITERIA[:1]), "req-2")
    assert [f.message for f in delta.findings] == [MESSAGE]


def test_an_answer_that_reports_nothing_new_still_answers_its_question():
    snap = _held("open")
    case, delta = _compiled(snap, _children(snap, "V-5", CRITERIA[:2]), "req-2")
    assert len(delta.answers) == 2
    assert [u.status for u in delta.question_updates] == ["answered"] * 2
    assert delta.request.outcome == "applied"


# The runs of a check.


def test_a_check_reports_a_cause_it_names_twice_once(monkeypatch):
    twice = CandidateDelta(findings=(_finding("n1", "a"), _finding("n2", "a")))
    use_spec(monkeypatch, "check_structure", consequence=lambda s, subject: twice)
    snap = h.bundle()
    delta = run_deterministic(snap, h.item(snap, "check_structure"))
    assert [f.message for f in delta.findings] == ["a"]
    (run,) = delta.runs
    assert len(run.findings) == 1
